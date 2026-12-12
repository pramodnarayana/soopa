import asyncio
import json

import structlog
from seedwork.domain.types import JsonDict

from edi.adapters.outbound.transformer.application.ports import EDITransformerPort
from edi.adapters.outbound.transformer.domain.envelope.edifact import EdifactEnvelopeBuilder
from edi.adapters.outbound.transformer.domain.envelope.x12 import X12EnvelopeBuilder
from edi.adapters.outbound.transformer.domain.exceptions import TransformationError
from edi.adapters.outbound.transformer.domain.parsed_payload import (
    ParsedEdiPayload,
    TransactionSet,
)
from edi.core.bots.facade import edi_to_json, json_to_edi
from edi.domain.exceptions import InvalidMessageFormatError
from edi.domain.routing.edi_envelope import (
    DEFAULT_EDIFACT_SYNTAX,
    EdiEnvelopeHeaders,
    resolve_segment_terminator_syntax,
)
from edi.domain.transaction.edi_tool_payload import resolve_default_version
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType
from edi.ports.outbound.edi_ast_codec_port import EdiAstCodecPort

logger = structlog.get_logger(__name__)


class BotsEDIAdapter(EDITransformerPort, EdiAstCodecPort):
    """
    Adapter to run the vendored BOTS EDI translation engine natively in-memory.
    No sub-processes, no external cron jobs.
    """

    def __init__(self) -> None:
        pass

    @staticmethod
    def _get_list_of_dicts(data: JsonDict, key: str) -> list[JsonDict]:
        val = data.get(key)
        if isinstance(val, dict):
            return [val]
        if isinstance(val, list):
            return [v for v in val if isinstance(v, dict)]
        return []

    @staticmethod
    def _get_dict(data: JsonDict, key: str) -> JsonDict:
        val = data.get(key)
        if isinstance(val, dict):
            return val
        return {}

    @staticmethod
    def _get_str(data: JsonDict, key: str, default: str = "") -> str:
        val = data.get(key)
        if val is None or val == "":
            return default
        return str(val).strip()

    def get_raw_ast(
        self,
        raw_edi: bytes,
        standard: EdiStandard | str = EdiStandard.X12,
        messagetype: str = EdiTransactionType.ENVELOPE,
    ) -> tuple[JsonDict, list[str]]:
        """Returns the raw AST dictionary and any validation errors."""
        editype = standard.value if isinstance(standard, EdiStandard) else str(standard).lower()
        try:
            json_result = edi_to_json(
                raw_edi=raw_edi, editype=editype, messagetype=messagetype, return_errors=True
            )
            data = json.loads(json_result)
            ast_dict = data.get("ast", {})
            errors = data.get("errors", [])
            # Clean up the error strings
            parsed_errors = [
                line.strip() for err in errors for line in str(err).split("\n") if line.strip()
            ]
            return ast_dict, parsed_errors
        except ValueError as e:
            error_msg = str(e)
            parsed_errors = [line.strip() for line in error_msg.split("\n") if line.strip()]
            logger.error("bots_adapter.validation_failed", error=error_msg)
            raise TransformationError(f"AST generation failed: {e}", errors=parsed_errors) from e
        except Exception as e:
            logger.exception("bots_adapter.system_error")
            raise TransformationError(f"AST generation failed: {e}", errors=[]) from e

    def serialize_to_edi(
        self,
        ast_dict: JsonDict | list[JsonDict],
        standard: str = EdiStandard.X12,
        *,
        segment_terminator: str | None = None,
        element_separator: str | None = None,
        subelement_separator: str | None = None,
    ) -> tuple[str, list[str]]:
        """
        Serializes a JSON AST back into raw EDI format using the Bots engine.
        """
        try:
            ast_json_str = json.dumps(ast_dict)
            syntax = resolve_segment_terminator_syntax(segment_terminator, standard)
            result = json_to_edi(
                json_ast=ast_json_str,
                editype=standard,
                messagetype="envelope",
                return_errors=True,
                record_sep=syntax.record_sep,
                add_crlfafterrecord_sep=syntax.add_crlfafterrecord_sep,
                field_sep=element_separator,
                sfield_sep=subelement_separator,
            )

            data = json.loads(result)
            edi_str = data.get("edi", "")
            errors = data.get("errors", [])

            # Clean up the error strings
            parsed_errors = [
                line.strip() for err in errors for line in str(err).split("\n") if line.strip()
            ]
            return edi_str, parsed_errors
        except Exception as e:
            logger.exception("Bots error during EDI serialization")
            raise TransformationError(f"EDI serialization failed: {e}") from e

    def build_envelope_ast(
        self,
        payload: JsonDict | list[JsonDict],
        *,
        standard: EdiStandard,
        transaction_type: str,
        version: str | None = None,
    ) -> JsonDict:
        """Wraps inner transaction JSON payloads inside an X12 or EDIFACT interchange envelope AST."""
        resolved_version = resolve_default_version(standard, version)
        headers = EdiEnvelopeHeaders(
            interchange_sender_id="TOOL_SENDER",
            interchange_receiver_id="TOOL_RECEIVER",
            gs_sender_id="TOOL_SENDER",
            gs_receiver_id="TOOL_RECEIVER",
            transaction_type=transaction_type,
            version=resolved_version,
            usage_indicator="T",
            syntax_identifier=DEFAULT_EDIFACT_SYNTAX if standard == EdiStandard.EDIFACT else None,
        )
        if standard == EdiStandard.EDIFACT:
            return EdifactEnvelopeBuilder.build(headers, payload)
        return X12EnvelopeBuilder.build(headers, payload)

    def _extract_x12_metadata(
        self, ast_dict: JsonDict
    ) -> tuple[str, str, str, str | None, str | None, list[TransactionSet]]:
        sender_id: str | None = None
        receiver_id: str | None = None
        interchange_control_number: str | None = None
        envelope_version: str | None = None
        usage_indicator: str | None = None
        transactions = []

        for isa_node in self._get_list_of_dicts(ast_dict, "interchange_ISA"):
            isa = self._get_dict(isa_node, "ISA")
            if isa:
                sender_id = self._get_str(isa, "ISA06")
                receiver_id = self._get_str(isa, "ISA08")
                interchange_control_number = self._get_str(isa, "ISA13")
                isa_version = self._get_str(isa, "ISA12") or None
                isa_usage = self._get_str(isa, "ISA15") or None
                if isa_usage:
                    usage_indicator = isa_usage.upper()
                if isa_version and not envelope_version:
                    envelope_version = isa_version

                for gs_node in self._get_list_of_dicts(isa_node, "group_GS"):
                    gs_record = self._get_dict(gs_node, "GS")
                    gs_sender: str | None = None
                    gs_receiver: str | None = None
                    gs_version: str | None = None
                    if gs_record:
                        gs_sender = self._get_str(gs_record, "GS02")
                        gs_receiver = self._get_str(gs_record, "GS03")
                        gs_version = self._get_str(gs_record, "GS08") or None
                        if gs_version:
                            envelope_version = gs_version

                    txn_version = gs_version or isa_version
                    for st_node in self._get_list_of_dicts(gs_node, "transaction_ST"):
                        st_record = self._get_dict(st_node, "ST")
                        if st_record:
                            txn_type = self._get_str(st_record, "ST01")
                            if not txn_type:
                                raise InvalidMessageFormatError(
                                    "Missing transaction type (ST01) in X12 payload"
                                )
                            transactions.append(
                                TransactionSet(
                                    transaction_type=txn_type,
                                    control_number=self._get_str(st_record, "ST02") or "",
                                    gs_sender_id=gs_sender,
                                    gs_receiver_id=gs_receiver,
                                    envelope_version=txn_version,
                                    data=st_node,
                                )
                            )

        if not sender_id or not receiver_id:
            raise InvalidMessageFormatError(
                "Invalid X12 Envelope: Missing ISA sender or receiver ID"
            )
        if not interchange_control_number:
            raise InvalidMessageFormatError("Invalid X12 Envelope: Missing ISA control number")

        return (
            sender_id,
            receiver_id,
            interchange_control_number,
            envelope_version,
            usage_indicator,
            transactions,
        )

    def _extract_edifact_metadata(
        self, ast_dict: JsonDict
    ) -> tuple[str, str, str, str | None, str | None, list[TransactionSet]]:
        sender_id: str | None = None
        receiver_id: str | None = None
        interchange_control_number: str | None = None
        envelope_version: str | None = None
        usage_indicator: str | None = None
        transactions = []

        for unb_node in self._get_list_of_dicts(ast_dict, "interchange_UNB"):
            unb = self._get_dict(unb_node, "UNB")
            if unb:
                sender_id = self._get_str(unb, "S002.0004")
                receiver_id = self._get_str(unb, "S003.0010")
                interchange_control_number = self._get_str(unb, "0020")
                test_flag = self._get_str(unb, "0035")
                usage_indicator = "T" if test_flag == "1" else "P"
                syntax_ver = self._get_str(unb, "S001.0002") or None
                if syntax_ver and not envelope_version:
                    envelope_version = syntax_ver

            for unh_node in self._get_list_of_dicts(unb_node, "transaction_UNH"):
                unh = self._get_dict(unh_node, "UNH")
                if unh:
                    unh02 = self._get_dict(unh, "UNH02")
                    txn_type = (
                        self._get_str(unh, "S009.0065")
                        or (self._get_str(unh02, "UNH02.01") if unh02 else "")
                        or None
                    )
                    if not txn_type:
                        raise InvalidMessageFormatError(
                            "Missing transaction type (S009.0065 / UNH02.01) in EDIFACT payload"
                        )
                    ver_part = self._get_str(unh, "S009.0052") or (
                        self._get_str(unh02, "UNH02.02") if unh02 else ""
                    )
                    rel_part = self._get_str(unh, "S009.0054") or (
                        self._get_str(unh02, "UNH02.03") if unh02 else ""
                    )
                    txn_version = f"{ver_part}{rel_part}" or envelope_version
                    if ver_part or rel_part:
                        envelope_version = txn_version
                    transactions.append(
                        TransactionSet(
                            transaction_type=txn_type,
                            control_number=self._get_str(unh, "0062")
                            or self._get_str(unh, "UNH01")
                            or "",
                            envelope_version=txn_version,
                            data=unh_node,
                        )
                    )

        if not sender_id or not receiver_id:
            raise InvalidMessageFormatError(
                "Invalid EDIFACT Envelope: Missing UNB sender or receiver ID"
            )
        if not interchange_control_number:
            raise InvalidMessageFormatError("Invalid EDIFACT Envelope: Missing UNB control number")

        return (
            sender_id,
            receiver_id,
            interchange_control_number,
            envelope_version,
            usage_indicator,
            transactions,
        )

    async def transform(
        self,
        raw_edi: bytes,
        editype: str = EdiStandard.X12,
        messagetype: str = EdiTransactionType.ENVELOPE,
    ) -> ParsedEdiPayload:
        """
        Executes the Bots translation process.

        This transforms raw X12/EDIFACT bytes into our pristine domain model.
        """
        logger.info(
            "bots_adapter.transform_started",
            payload_length=len(raw_edi),
        )

        # Validate payload before attempting to load backend
        if not raw_edi:
            raise TransformationError("Payload is completely empty, Bots engine aborted.")

        try:
            ast_dict, errors = await asyncio.to_thread(
                self.get_raw_ast, raw_edi, standard=editype, messagetype=messagetype
            )
            if errors:
                raise TransformationError(
                    f"Validation failed with {len(errors)} errors", errors=errors
                )

            extractors = {
                "edifact": self._extract_edifact_metadata,
                "x12": self._extract_x12_metadata,
            }
            extractor = extractors.get(editype.lower())
            if not extractor:
                raise TransformationError(
                    f"Unsupported EDI standard for metadata extraction: {editype}"
                )

            (
                sender_id,
                receiver_id,
                interchange_control_number,
                envelope_version,
                usage_indicator,
                transactions,
            ) = extractor(ast_dict)

            return ParsedEdiPayload(
                sender_id=sender_id,
                receiver_id=receiver_id,
                interchange_control_number=interchange_control_number,
                envelope_version=envelope_version,
                usage_indicator=usage_indicator,
                transactions=transactions,
            )
        except TransformationError:
            raise
        except Exception as e:
            raise TransformationError(f"Translation failed: {e}") from e
