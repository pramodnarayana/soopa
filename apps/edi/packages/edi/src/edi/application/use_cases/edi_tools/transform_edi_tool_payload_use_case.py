"""Use Case for interactive EDI Tool bidirectional format transformation & inspection."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

import structlog
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.canonical import (
    CanonicalMappedDocument,
    CanonicalMapperRegistry,
    build_default_canonical_registry,
)
from edi.domain.exceptions import (
    EdiError,
    EdiTransformationError,
    EdiValidationError,
    InvalidMessageFormatError,
    OrchestrationError,
)
from edi.domain.transaction.edi_tool_payload import (
    NormalizedAstInput,
    NormalizedBusinessJsonInput,
    NormalizedTransactionsInput,
    apply_version_to_ast,
    build_business_api_payload,
    detect_edi_standard_from_raw,
    extract_edi_tool_metadata,
    normalize_json_to_edi_input,
    resolve_default_version,
)
from edi.domain.transaction.enums import EdiStandard
from edi.ports.outbound.edi_ast_codec_port import EdiAstCodecPort

logger = structlog.get_logger(__name__)


class EdiToolAction(StrEnum):
    EDI_TO_JSON = "EDI_TO_JSON"
    JSON_TO_EDI = "JSON_TO_EDI"


@dataclass(frozen=True, kw_only=True)
class TransformEdiToolCommand:
    action: EdiToolAction
    payload: str
    standard: EdiStandard | None = None
    version: str | None = None
    transaction_type: str | None = None


@dataclass(frozen=True, kw_only=True)
class TransformEdiToolResult:
    result: str | None = None
    valid: bool = False
    error: str | None = None
    detected_standard: str | None = None
    detected_version: str | None = None
    detected_transaction_type: str | None = None
    api_payload: str | None = None
    business_json: str | None = None
    business_api_payload: str | None = None
    normalized_edi_json: str | None = None


def _build_structured_error(
    status: str, errors: list[str] | None = None, message: str | None = None
) -> str:
    payload: dict[str, object] = {"status": status}
    if errors is not None:
        payload["errors"] = errors
    if message is not None:
        payload["message"] = message
    return json.dumps(payload, indent=2)


def _missing_transaction_type_result(
    standard: EdiStandard, detail: str
) -> Result[tuple[JsonDict, str, str | None], TransformEdiToolResult]:
    logger.error("edi_tool.missing_transaction_type", standard=standard.value)
    return Result.fail(
        TransformEdiToolResult(
            result=None,
            valid=False,
            error=_build_structured_error("fatal_validation_failed", errors=[detail]),
            detected_standard=standard.value.upper(),
        )
    )


class TransformEdiToolPayloadUseCase:
    """Executes EDI<->JSON validation and Postman API Payload generation via EdiAstCodecPort."""

    def __init__(
        self,
        codec: EdiAstCodecPort,
        *,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self._codec = codec
        self._canonical_registry = canonical_registry or build_default_canonical_registry()

    async def execute(
        self, command: TransformEdiToolCommand
    ) -> Result[TransformEdiToolResult, EdiError]:
        try:
            if command.action == EdiToolAction.EDI_TO_JSON:
                return await self._edi_to_json(command)
            return await self._json_to_edi(command)
        except EdiTransformationError as exc:
            if exc.errors:
                logger.error("edi_tool.validation_failed", errors=exc.errors)
                return Result.ok(
                    TransformEdiToolResult(
                        result=None,
                        valid=False,
                        error=_build_structured_error("fatal_validation_failed", errors=exc.errors),
                    )
                )
            logger.exception("edi_tool.system_error")
            return Result.ok(
                TransformEdiToolResult(
                    result=None,
                    valid=False,
                    error=_build_structured_error("system_error", message=str(exc)),
                )
            )
        except json.JSONDecodeError as exc:
            logger.error("edi_tool.invalid_json_syntax", error=str(exc))
            return Result.ok(
                TransformEdiToolResult(
                    result=None,
                    valid=False,
                    error=_build_structured_error("invalid_json", message=str(exc)),
                )
            )
        except InvalidMessageFormatError as exc:
            logger.error("edi_tool.invalid_format", error=str(exc))
            return Result.ok(
                TransformEdiToolResult(
                    result=None,
                    valid=False,
                    error=_build_structured_error("fatal_validation_failed", errors=[str(exc)]),
                )
            )
        except OrchestrationError as exc:
            logger.exception("edi_tool.transformation_failed")
            return Result.ok(
                TransformEdiToolResult(
                    result=None,
                    valid=False,
                    error=_build_structured_error("system_error", message=str(exc)),
                )
            )

    async def _edi_to_json(
        self, command: TransformEdiToolCommand
    ) -> Result[TransformEdiToolResult, EdiError]:
        raw_bytes = command.payload.encode("utf-8")
        target_standard = detect_edi_standard_from_raw(raw_bytes, explicit=command.standard)
        logger.info(
            "edi_tool.received_payload",
            payload_length=len(raw_bytes),
            standard=target_standard.value,
        )

        ast_dict, errors = await asyncio.to_thread(
            self._codec.get_raw_ast, raw_bytes, standard=target_standard
        )
        extracted = extract_edi_tool_metadata(ast_dict)
        effective_standard = extracted.standard or target_standard
        detected_std_label = effective_standard.value.upper()
        api_payload_str = (
            json.dumps(extracted.api_payload, indent=2) if extracted.api_payload else None
        )

        envelope = {
            "meta": {
                "valid": not errors,
                "validation_errors": errors,
                "standard": detected_std_label,
                "version": extracted.version,
                "transaction_type": extracted.transaction_type,
            },
            "data": ast_dict,
        }
        result_str = json.dumps(envelope, indent=2)

        if not errors:
            logger.info(
                "edi_tool.success",
                ast_keys=list(ast_dict.keys()),
                result_length=len(result_str),
            )

        business_json_str: str | None = None
        business_api_payload_str: str | None = None
        if extracted.transaction_type and extracted.transactions:
            mapped_docs: list[JsonDict] = []
            for tx_node in extracted.transactions:
                map_res = self._canonical_registry.map_to_business_json(
                    effective_standard,
                    extracted.transaction_type,
                    tx_node,
                    standard_version=extracted.version,
                )
                if map_res.is_err:
                    map_err = map_res.unwrap_err()
                    logger.error(
                        "edi_tool.business_json_projection_failed",
                        standard=effective_standard.value,
                        transaction_type=extracted.transaction_type,
                        error_code=map_err.code.value,
                        reason=map_err.message,
                    )
                    mapped_docs = []
                    break
                outcome = map_res.unwrap()
                if not isinstance(outcome, CanonicalMappedDocument):
                    logger.info(
                        "edi_tool.business_json_projection_unsupported",
                        standard=effective_standard.value,
                        transaction_type=extracted.transaction_type,
                    )
                    mapped_docs = []
                    break
                mapped_docs.append(outcome.payload)
            if mapped_docs:
                business_val = cast(
                    "JsonValue", mapped_docs[0] if len(mapped_docs) == 1 else mapped_docs
                )
                business_json_str = json.dumps(business_val, indent=2)
                business_api_payload_str = json.dumps(
                    build_business_api_payload(
                        mapped_docs,
                        transaction_type=extracted.transaction_type,
                    ),
                    indent=2,
                )

        return Result.ok(
            TransformEdiToolResult(
                result=result_str,
                valid=not errors,
                error="\n".join(errors) if errors else None,
                detected_standard=detected_std_label,
                detected_version=extracted.version,
                detected_transaction_type=extracted.transaction_type,
                api_payload=api_payload_str,
                business_json=business_json_str,
                business_api_payload=business_api_payload_str,
            )
        )

    def _prepare_ast_for_json_input(
        self,
        normalized: NormalizedAstInput | NormalizedTransactionsInput | NormalizedBusinessJsonInput,
        command: TransformEdiToolCommand,
    ) -> Result[tuple[JsonDict, str, str | None], TransformEdiToolResult]:
        if isinstance(normalized, NormalizedAstInput):
            ast_dict = normalized.ast_dict
            if command.version and command.version.strip():
                ast_dict = apply_version_to_ast(
                    ast_dict,
                    standard=normalized.standard,
                    version=command.version,
                )
            target_version = extract_edi_tool_metadata(ast_dict).version or resolve_default_version(
                normalized.standard, command.version
            )
            return Result.ok((ast_dict, target_version, normalized.transaction_type))

        if isinstance(normalized, NormalizedBusinessJsonInput):
            return self._prepare_ast_from_business_json(normalized, command)

        tx_type = normalized.transaction_type or TransactionTypeResolver.resolve(
            explicit_type=command.transaction_type,
            payload=cast("JsonValue", normalized.transactions),
        )
        if not tx_type:
            return _missing_transaction_type_result(
                normalized.standard,
                "Missing transaction_type for inner transaction payload (e.g., '204', '850', 'ORDERS').",
            )
        target_version = resolve_default_version(normalized.standard, command.version)
        ast_dict = self._codec.build_envelope_ast(
            normalized.transactions,
            standard=normalized.standard,
            transaction_type=tx_type,
            version=target_version,
        )
        return Result.ok((ast_dict, target_version, tx_type))

    def _prepare_ast_from_business_json(
        self,
        normalized: NormalizedBusinessJsonInput,
        command: TransformEdiToolCommand,
    ) -> Result[tuple[JsonDict, str, str | None], TransformEdiToolResult]:
        bots_txns: list[JsonDict] = []
        resolved_biz_tx: str | None = normalized.transaction_type
        for biz_doc in normalized.documents:
            bots_res = self._canonical_registry.to_bots_ast(
                biz_doc, standard_version=command.version
            )
            if bots_res.is_err:
                err = bots_res.unwrap_err()
                logger.error(
                    "edi_tool.canonical_validation_failed",
                    standard=normalized.standard.value,
                    error_code=err.code.value,
                    reason=err.message,
                )
                return Result.fail(
                    TransformEdiToolResult(
                        result=None,
                        valid=False,
                        error=_build_structured_error(
                            "fatal_validation_failed",
                            errors=[err.message],
                        ),
                        detected_standard=normalized.standard.value.upper(),
                        detected_transaction_type=resolved_biz_tx,
                    )
                )
            bots_txns.append(bots_res.unwrap())
            if not resolved_biz_tx:
                resolved_biz_tx = self._canonical_registry.resolve_transaction_type(biz_doc)

        tx_type = resolved_biz_tx or TransactionTypeResolver.resolve(
            explicit_type=command.transaction_type,
            payload=normalized.documents[0],
            canonical_registry=self._canonical_registry,
        )
        if not tx_type:
            return _missing_transaction_type_result(
                normalized.standard,
                "Missing transaction_type for canonical Business JSON payload.",
            )
        target_version = resolve_default_version(normalized.standard, command.version)
        ast_payload: JsonDict | list[JsonDict] = bots_txns[0] if len(bots_txns) == 1 else bots_txns
        ast_dict = self._codec.build_envelope_ast(
            ast_payload,
            standard=normalized.standard,
            transaction_type=tx_type,
            version=target_version,
        )
        return Result.ok((ast_dict, target_version, tx_type))

    async def _json_to_edi(
        self, command: TransformEdiToolCommand
    ) -> Result[TransformEdiToolResult, EdiError]:
        parsed_json = cast("JsonValue", json.loads(command.payload))
        normalized = normalize_json_to_edi_input(
            parsed_json,
            explicit_standard=command.standard,
            explicit_transaction_type=command.transaction_type,
        )
        if normalized is None:
            logger.error(
                "edi_tool.invalid_payload_structure",
                standard=command.standard.value if command.standard else None,
            )
            return Result.fail(
                EdiValidationError.with_message(
                    "Invalid JSON payload structure. Must be a non-empty object or list of objects."
                )
            )

        prep_res = self._prepare_ast_for_json_input(normalized, command)
        if prep_res.is_err:
            return Result.ok(prep_res.unwrap_err())
        ast_dict, target_version, tx_type = prep_res.unwrap()

        edi_str, errors = await asyncio.to_thread(
            self._codec.serialize_to_edi, ast_dict, standard=normalized.standard
        )
        fatal_errors = [e for e in errors if not e.startswith("[W")]
        detected_std_label = normalized.standard.value.upper()
        normalized_edi_json_str = json.dumps(
            {
                "meta": {
                    "valid": not fatal_errors,
                    "validation_errors": fatal_errors,
                    "standard": detected_std_label,
                    "version": target_version,
                    "transaction_type": tx_type,
                },
                "data": ast_dict,
            },
            indent=2,
        )

        if fatal_errors:
            return Result.ok(
                TransformEdiToolResult(
                    result=edi_str,
                    valid=False,
                    error="\n".join(fatal_errors),
                    detected_standard=detected_std_label,
                    detected_version=target_version,
                    detected_transaction_type=tx_type,
                    normalized_edi_json=normalized_edi_json_str,
                )
            )

        return Result.ok(
            TransformEdiToolResult(
                result=edi_str,
                valid=True,
                detected_standard=detected_std_label,
                detected_version=target_version,
                detected_transaction_type=tx_type,
                normalized_edi_json=normalized_edi_json_str,
            )
        )
