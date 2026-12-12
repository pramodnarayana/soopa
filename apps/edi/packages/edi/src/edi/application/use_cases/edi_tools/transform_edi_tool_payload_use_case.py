"""Use Case for interactive EDI Tool bidirectional format transformation & inspection."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

import structlog
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonValue

from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.exceptions import (
    EdiError,
    EdiTransformationError,
    EdiValidationError,
    InvalidMessageFormatError,
    OrchestrationError,
)
from edi.domain.transaction.edi_tool_payload import (
    NormalizedAstInput,
    apply_version_to_ast,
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


def _build_structured_error(
    status: str, errors: list[str] | None = None, message: str | None = None
) -> str:
    payload: dict[str, object] = {"status": status}
    if errors is not None:
        payload["errors"] = errors
    if message is not None:
        payload["message"] = message
    return json.dumps(payload, indent=2)


class TransformEdiToolPayloadUseCase:
    """Executes EDI<->JSON validation and Postman API Payload generation via EdiAstCodecPort."""

    def __init__(self, codec: EdiAstCodecPort) -> None:
        self._codec = codec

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

        return Result.ok(
            TransformEdiToolResult(
                result=result_str,
                valid=not errors,
                error="\n".join(errors) if errors else None,
                detected_standard=detected_std_label,
                detected_version=extracted.version,
                detected_transaction_type=extracted.transaction_type,
                api_payload=api_payload_str,
            )
        )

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
            tx_type = normalized.transaction_type
        else:
            tx_type = normalized.transaction_type or TransactionTypeResolver.resolve(
                explicit_type=command.transaction_type,
                payload=cast("JsonValue", normalized.transactions),
            )
            if not tx_type:
                logger.error(
                    "edi_tool.missing_transaction_type",
                    standard=normalized.standard.value,
                )
                return Result.ok(
                    TransformEdiToolResult(
                        result=None,
                        valid=False,
                        error=_build_structured_error(
                            "fatal_validation_failed",
                            errors=[
                                "Missing transaction_type for inner transaction payload (e.g., '204', '850', 'ORDERS')."
                            ],
                        ),
                        detected_standard=normalized.standard.value.upper(),
                    )
                )
            target_version = resolve_default_version(normalized.standard, command.version)
            ast_dict = self._codec.build_envelope_ast(
                normalized.transactions,
                standard=normalized.standard,
                transaction_type=tx_type,
                version=target_version,
            )

        edi_str, errors = await asyncio.to_thread(
            self._codec.serialize_to_edi, ast_dict, standard=normalized.standard
        )
        fatal_errors = [e for e in errors if not e.startswith("[W")]
        detected_std_label = normalized.standard.value.upper()

        if fatal_errors:
            return Result.ok(
                TransformEdiToolResult(
                    result=edi_str,
                    valid=False,
                    error="\n".join(fatal_errors),
                    detected_standard=detected_std_label,
                    detected_version=target_version,
                    detected_transaction_type=tx_type,
                )
            )

        return Result.ok(
            TransformEdiToolResult(
                result=edi_str,
                valid=True,
                detected_standard=detected_std_label,
                detected_version=target_version,
                detected_transaction_type=tx_type,
            )
        )
