"""Pure domain helpers for EDI Tool AST metadata extraction, Postman API payloads, and version overrides."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from edi.domain.canonical.format_detector import is_business_json_dict
from edi.domain.routing.edi_envelope import DEFAULT_EDIFACT_VERSION, DEFAULT_X12_VERSION
from edi.domain.transaction.enums import EdiStandard
from edi.domain.types import JsonDict, JsonValue

_X12_TRANSACTION_ENVELOPE_KEYS = frozenset({"ST", "SE"})
_EDIFACT_MESSAGE_ENVELOPE_KEYS = frozenset({"UNH", "UNT"})
DEFAULT_TOOL_ACCOUNT_PLACEHOLDER = "<PARTNER_ACCOUNT_ID>"


@dataclass(frozen=True, kw_only=True)
class ExtractedEdiToolMetadata:
    """Detected envelope metadata and Postman-ready outbound JSON payload extracted from raw AST."""

    standard: EdiStandard | None
    version: str | None
    transaction_type: str | None
    api_payload: JsonDict | None
    transactions: tuple[JsonDict, ...] = ()


@dataclass(frozen=True, kw_only=True)
class NormalizedAstInput:
    """Normalized full Bots AST JSON input ready for version override and serialization."""

    ast_dict: JsonDict
    standard: EdiStandard
    transaction_type: str | None


@dataclass(frozen=True, kw_only=True)
class NormalizedTransactionsInput:
    """Normalized inner transaction or Postman API JSON input requiring envelope wrapping."""

    transactions: JsonDict | list[JsonDict]
    standard: EdiStandard
    transaction_type: str | None


@dataclass(frozen=True, kw_only=True)
class NormalizedBusinessJsonInput:
    """Normalized Canonical Business JSON document(s) requiring canonical-to-Bots AST mapping."""

    documents: list[JsonDict]
    standard: EdiStandard
    transaction_type: str | None


NormalizedJsonToEdiInput = (
    NormalizedAstInput | NormalizedTransactionsInput | NormalizedBusinessJsonInput
)


def build_business_api_payload(
    documents: Sequence[JsonDict],
    *,
    transaction_type: str | None = None,
) -> JsonDict:
    """Wrap one or more Canonical Business JSON documents into an outbound API request envelope."""
    payload_val: JsonValue = documents[0] if len(documents) == 1 else list(documents)
    return {
        "account_id": DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
        **({"transaction_type": transaction_type} if transaction_type else {}),
        "payload": payload_val,
    }


def detect_edi_standard_from_raw(
    raw_edi: bytes,
    explicit: EdiStandard | None = None,
) -> EdiStandard:
    """Detects X12 vs EDIFACT standard from raw interchange bytes unless explicitly specified."""
    if explicit is not None:
        return explicit
    head = raw_edi.lstrip()[:4].upper()
    if head.startswith((b"UNA", b"UNB")):
        return EdiStandard.EDIFACT
    return EdiStandard.X12


def _as_dict_list(value: JsonValue | None) -> list[JsonDict]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _as_clean_str(value: JsonValue | None) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _strip_keys(record: JsonDict, excluded_keys: frozenset[str]) -> JsonDict:
    return {key: val for key, val in record.items() if key not in excluded_keys}


def _extract_x12_metadata(ast_dict: JsonDict) -> ExtractedEdiToolMetadata:
    interchanges = _as_dict_list(ast_dict.get("interchange_ISA"))
    if not interchanges:
        return ExtractedEdiToolMetadata(
            standard=EdiStandard.X12, version=None, transaction_type=None, api_payload=None
        )

    detected_version: str | None = None
    detected_tx_types: list[str] = []
    detected_gs_versions: list[str] = []
    extracted_txns: list[JsonDict] = []

    for isa_node in interchanges:
        isa_header = isa_node.get("ISA")
        isa_version = (
            _as_clean_str(isa_header.get("ISA12")) if isinstance(isa_header, dict) else None
        )
        for gs_node in _as_dict_list(isa_node.get("group_GS")):
            gs_header = gs_node.get("GS")
            gs_version = (
                _as_clean_str(gs_header.get("GS08")) if isinstance(gs_header, dict) else None
            )
            effective_ver = gs_version or isa_version
            if effective_ver and effective_ver not in detected_gs_versions:
                detected_gs_versions.append(effective_ver)
            if detected_version is None and effective_ver:
                detected_version = effective_ver
            for st_node in _as_dict_list(gs_node.get("transaction_ST")):
                st_header = st_node.get("ST")
                if isinstance(st_header, dict):
                    tx_type = _as_clean_str(st_header.get("ST01"))
                    if tx_type and tx_type not in detected_tx_types:
                        detected_tx_types.append(tx_type)
                stripped = _strip_keys(st_node, _X12_TRANSACTION_ENVELOPE_KEYS)
                if stripped:
                    extracted_txns.append(stripped)

    primary_tx_type = detected_tx_types[0] if detected_tx_types else None
    is_homogeneous = len(detected_tx_types) <= 1 and len(detected_gs_versions) <= 1
    api_payload_txns: list[JsonValue] = list(extracted_txns)
    api_payload: JsonDict | None = (
        {
            "account_id": DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
            **({"transaction_type": primary_tx_type} if primary_tx_type else {}),
            "payload": api_payload_txns,
        }
        if extracted_txns and is_homogeneous
        else None
    )

    return ExtractedEdiToolMetadata(
        standard=EdiStandard.X12,
        version=detected_version,
        transaction_type=primary_tx_type,
        api_payload=api_payload,
        transactions=tuple(extracted_txns) if is_homogeneous else (),
    )


def _extract_edifact_unh_fields(unh_header: JsonDict) -> tuple[str | None, str | None]:
    # Real Bots EDIFACT envelope grammar uses S009.*; fallback supports legacy UNH02.* keys.
    tx_type = _as_clean_str(unh_header.get("S009.0065"))
    ver = _as_clean_str(unh_header.get("S009.0052"))
    rel = _as_clean_str(unh_header.get("S009.0054"))

    if tx_type is None or (ver is None and rel is None):
        unh02 = unh_header.get("UNH02")
        if isinstance(unh02, dict):
            tx_type = (
                tx_type
                or _as_clean_str(unh02.get("UNH02.01"))
                or _as_clean_str(unh02.get("UNH0201"))
            )
            ver = ver or _as_clean_str(unh02.get("UNH02.02")) or _as_clean_str(unh02.get("UNH0202"))
            rel = rel or _as_clean_str(unh02.get("UNH02.03")) or _as_clean_str(unh02.get("UNH0203"))
        else:
            tx_type = (
                tx_type
                or _as_clean_str(unh_header.get("UNH02.01"))
                or _as_clean_str(unh_header.get("UNH0201"))
            )
            ver = (
                ver
                or _as_clean_str(unh_header.get("UNH02.02"))
                or _as_clean_str(unh_header.get("UNH0202"))
            )
            rel = (
                rel
                or _as_clean_str(unh_header.get("UNH02.03"))
                or _as_clean_str(unh_header.get("UNH0203"))
            )

    version = f"{ver}{rel}" if (ver and rel) else (ver or rel)
    return tx_type, version


def _extract_edifact_metadata(ast_dict: JsonDict) -> ExtractedEdiToolMetadata:
    interchanges = _as_dict_list(ast_dict.get("interchange_UNB"))
    if not interchanges:
        return ExtractedEdiToolMetadata(
            standard=EdiStandard.EDIFACT, version=None, transaction_type=None, api_payload=None
        )

    detected_version: str | None = None
    detected_tx_types: list[str] = []
    detected_versions: list[str] = []
    extracted_msgs: list[JsonDict] = []

    for unb_node in interchanges:
        containers: list[JsonDict] = [unb_node]
        containers.extend(_as_dict_list(unb_node.get("group_UNG")))
        for container in containers:
            unh_nodes = _as_dict_list(container.get("transaction_UNH")) or _as_dict_list(
                container.get("message_UNH")
            )
            for unh_node in unh_nodes:
                unh_header = unh_node.get("UNH")
                if isinstance(unh_header, dict):
                    tx_type, ver = _extract_edifact_unh_fields(unh_header)
                    if tx_type and tx_type not in detected_tx_types:
                        detected_tx_types.append(tx_type)
                    if ver and ver not in detected_versions:
                        detected_versions.append(ver)
                    if detected_version is None and ver:
                        detected_version = ver
                stripped = _strip_keys(unh_node, _EDIFACT_MESSAGE_ENVELOPE_KEYS)
                if stripped:
                    extracted_msgs.append(stripped)

    primary_tx_type = detected_tx_types[0] if detected_tx_types else None
    is_homogeneous = len(detected_tx_types) <= 1 and len(detected_versions) <= 1
    api_payload_msgs: list[JsonValue] = list(extracted_msgs)
    api_payload: JsonDict | None = (
        {
            "account_id": DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
            **({"transaction_type": primary_tx_type} if primary_tx_type else {}),
            "payload": api_payload_msgs,
        }
        if extracted_msgs and is_homogeneous
        else None
    )

    return ExtractedEdiToolMetadata(
        standard=EdiStandard.EDIFACT,
        version=detected_version,
        transaction_type=primary_tx_type,
        api_payload=api_payload,
        transactions=tuple(extracted_msgs) if is_homogeneous else (),
    )


def extract_edi_tool_metadata(ast_dict: JsonDict) -> ExtractedEdiToolMetadata:
    """Extracts standard, EDI version, transaction type, and Postman API JSON from a Bots AST."""
    if "interchange_ISA" in ast_dict:
        return _extract_x12_metadata(ast_dict)
    if "interchange_UNB" in ast_dict:
        return _extract_edifact_metadata(ast_dict)
    return ExtractedEdiToolMetadata(
        standard=None,
        version=None,
        transaction_type=None,
        api_payload=None,
    )


def _split_edifact_version(clean_version: str) -> tuple[str, str]:
    normalized = clean_version.upper()
    if len(normalized) >= 2 and normalized[0].isalpha():
        return normalized[0], normalized[1:]
    return "D", normalized


def _apply_edifact_version_to_container(
    container: JsonDict,
    release_ver: str,
    release_num: str,
) -> JsonDict:
    copy_node: JsonDict = dict(container)
    for key in ("transaction_UNH", "message_UNH"):
        if key not in container:
            continue
        updated_msgs: list[JsonValue] = []
        for unh_node in _as_dict_list(container.get(key)):
            unh_copy: JsonDict = dict(unh_node)
            unh_val = unh_node.get("UNH")
            if isinstance(unh_val, dict):
                unh_header = dict(unh_val)
                if "S009.0052" in unh_header or "S009.0054" in unh_header or "0062" in unh_header:
                    unh_header["S009.0052"] = release_ver
                    unh_header["S009.0054"] = release_num
                else:
                    unh02_val = unh_header.get("UNH02")
                    if isinstance(unh02_val, dict):
                        unh02 = dict(unh02_val)
                        if "UNH02.02" in unh02 or "UNH02.03" in unh02:
                            unh02["UNH02.02"] = release_ver
                            unh02["UNH02.03"] = release_num
                        else:
                            unh02["UNH0202"] = release_ver
                            unh02["UNH0203"] = release_num
                        unh_header["UNH02"] = unh02
                unh_copy["UNH"] = unh_header
            updated_msgs.append(unh_copy)
        copy_node[key] = updated_msgs
    return copy_node


def _apply_x12_version_to_interchanges(ast_dict: JsonDict, clean_version: str) -> JsonDict:
    isa_version = clean_version[:5] if len(clean_version) >= 5 else clean_version
    updated_interchanges: list[JsonValue] = []
    for isa_node in _as_dict_list(ast_dict.get("interchange_ISA")):
        isa_copy: JsonDict = dict(isa_node)
        isa_val = isa_node.get("ISA")
        if isinstance(isa_val, dict):
            isa_header = dict(isa_val)
            isa_header["ISA12"] = isa_version
            isa_copy["ISA"] = isa_header
        updated_groups: list[JsonValue] = []
        for gs_node in _as_dict_list(isa_node.get("group_GS")):
            gs_copy: JsonDict = dict(gs_node)
            gs_val = gs_node.get("GS")
            if isinstance(gs_val, dict):
                gs_header = dict(gs_val)
                gs_header["GS08"] = clean_version
                gs_copy["GS"] = gs_header
            updated_groups.append(gs_copy)
        if updated_groups:
            isa_copy["group_GS"] = updated_groups
        updated_interchanges.append(isa_copy)
    return {**ast_dict, "interchange_ISA": updated_interchanges}


def _apply_edifact_version_to_interchanges(ast_dict: JsonDict, clean_version: str) -> JsonDict:
    release_ver, release_num = _split_edifact_version(clean_version)
    updated_unb: list[JsonValue] = []
    for unb_node in _as_dict_list(ast_dict.get("interchange_UNB")):
        unb_copy = _apply_edifact_version_to_container(unb_node, release_ver, release_num)
        if "group_UNG" in unb_node:
            updated_groups: list[JsonValue] = [
                _apply_edifact_version_to_container(ung_node, release_ver, release_num)
                for ung_node in _as_dict_list(unb_node.get("group_UNG"))
            ]
            unb_copy["group_UNG"] = updated_groups
        updated_unb.append(unb_copy)
    return {**ast_dict, "interchange_UNB": updated_unb}


def apply_version_to_ast(
    ast_dict: JsonDict,
    *,
    standard: EdiStandard,
    version: str,
) -> JsonDict:
    """Applies a target standard version to a full Bots AST before serialization."""
    clean_version = version.strip()
    if not clean_version:
        return ast_dict

    if standard == EdiStandard.X12 and "interchange_ISA" in ast_dict:
        return _apply_x12_version_to_interchanges(ast_dict, clean_version)

    if standard == EdiStandard.EDIFACT and "interchange_UNB" in ast_dict:
        return _apply_edifact_version_to_interchanges(ast_dict, clean_version)

    return ast_dict


def _infer_standard(raw: JsonDict | list[JsonDict], explicit: EdiStandard | None) -> EdiStandard:
    if explicit is not None:
        return explicit
    first = raw[0] if isinstance(raw, list) and raw else (raw if isinstance(raw, dict) else {})
    if any(key in first for key in ("interchange_ISA", "ISA", "GS", "ST")):
        return EdiStandard.X12
    if any(key in first for key in ("interchange_UNB", "UNB", "UNG", "UNH", "BGM")):
        return EdiStandard.EDIFACT
    return EdiStandard.X12


def _extract_tx_type_from_transactions(
    transactions: JsonDict | list[JsonDict],
) -> str | None:
    first = (
        transactions[0]
        if isinstance(transactions, list) and transactions
        else (transactions if isinstance(transactions, dict) else {})
    )
    st = first.get("ST")
    if isinstance(st, dict):
        st01 = _as_clean_str(st.get("ST01"))
        if st01:
            return st01
    unh = first.get("UNH")
    if isinstance(unh, dict):
        tx_type, _ = _extract_edifact_unh_fields(unh)
        return tx_type
    return None


def resolve_default_version(standard: EdiStandard, version: str | None) -> str:
    """Returns stripped target version or the platform default for the EDI standard."""
    if version and version.strip():
        return version.strip()
    if standard == EdiStandard.EDIFACT:
        return DEFAULT_EDIFACT_VERSION
    return DEFAULT_X12_VERSION


def _infer_business_json_standard(
    documents: Sequence[JsonDict], explicit: EdiStandard | None
) -> EdiStandard:
    if documents:
        raw_std = _as_clean_str(documents[0].get("standard"))
        if raw_std:
            lowered = raw_std.lower()
            if lowered == EdiStandard.EDIFACT.value:
                return EdiStandard.EDIFACT
            if lowered == EdiStandard.X12.value:
                return EdiStandard.X12
    return explicit or EdiStandard.X12


def _as_homogeneous_business_docs(value: JsonDict | list[JsonDict]) -> list[JsonDict] | None:
    items = [value] if isinstance(value, dict) else value
    flags = [is_business_json_dict(item) for item in items]
    if all(flags):
        return list(items)
    return None


def _normalize_payload_envelope(
    unwrapped: JsonDict,
    *,
    explicit_standard: EdiStandard | None,
    explicit_transaction_type: str | None,
) -> NormalizedJsonToEdiInput | None:
    inner = unwrapped.get("payload")
    if not isinstance(inner, (dict, list)):
        return None
    if isinstance(inner, dict) and not inner:
        return None
    if isinstance(inner, list) and (
        not inner or not all(isinstance(item, dict) and bool(item) for item in inner)
    ):
        return None
    payload_tx_type = _as_clean_str(unwrapped.get("transaction_type"))
    tx_nodes: JsonDict | list[JsonDict] = (
        [item for item in inner if isinstance(item, dict)] if isinstance(inner, list) else inner
    )
    return _normalize_transaction_or_business_nodes(
        tx_nodes,
        explicit_standard=explicit_standard,
        explicit_transaction_type=explicit_transaction_type or payload_tx_type,
    )


def _normalize_transaction_or_business_nodes(
    tx_nodes: JsonDict | list[JsonDict],
    *,
    explicit_standard: EdiStandard | None,
    explicit_transaction_type: str | None,
) -> NormalizedJsonToEdiInput | None:
    biz_docs = _as_homogeneous_business_docs(tx_nodes)
    if biz_docs is not None:
        resolved_tx = _as_clean_str(explicit_transaction_type) or _as_clean_str(
            biz_docs[0].get("transaction_type")
        )
        return NormalizedBusinessJsonInput(
            documents=biz_docs,
            standard=_infer_business_json_standard(biz_docs, explicit_standard),
            transaction_type=resolved_tx,
        )
    if isinstance(tx_nodes, list) and any(is_business_json_dict(item) for item in tx_nodes):
        return None
    resolved_std = _infer_standard(tx_nodes, explicit_standard)
    resolved_tx = _as_clean_str(explicit_transaction_type) or _extract_tx_type_from_transactions(
        tx_nodes
    )
    return NormalizedTransactionsInput(
        transactions=tx_nodes,
        standard=resolved_std,
        transaction_type=resolved_tx,
    )


def normalize_json_to_edi_input(
    raw_value: JsonValue,
    *,
    explicit_standard: EdiStandard | None = None,
    explicit_transaction_type: str | None = None,
) -> NormalizedJsonToEdiInput | None:
    """Normalizes raw JSON-to-EDI input from AST, Business JSON, or Postman API Payload shape."""
    unwrapped = (
        raw_value["data"]
        if isinstance(raw_value, dict) and "data" in raw_value and "meta" in raw_value
        else raw_value
    )

    if not isinstance(unwrapped, (dict, list)):
        return None
    if isinstance(unwrapped, dict) and not unwrapped:
        return None
    if isinstance(unwrapped, list) and (
        not unwrapped or not all(isinstance(item, dict) and bool(item) for item in unwrapped)
    ):
        return None

    if isinstance(unwrapped, dict) and (
        "interchange_ISA" in unwrapped or "interchange_UNB" in unwrapped
    ):
        resolved_std = EdiStandard.EDIFACT if "interchange_UNB" in unwrapped else EdiStandard.X12
        extracted = extract_edi_tool_metadata(unwrapped)
        return NormalizedAstInput(
            ast_dict=unwrapped,
            standard=resolved_std,
            transaction_type=_as_clean_str(explicit_transaction_type) or extracted.transaction_type,
        )

    if (
        isinstance(unwrapped, dict)
        and "payload" in unwrapped
        and not is_business_json_dict(unwrapped)
    ):
        return _normalize_payload_envelope(
            unwrapped,
            explicit_standard=explicit_standard,
            explicit_transaction_type=explicit_transaction_type,
        )

    tx_nodes_bare: JsonDict | list[JsonDict] = (
        [item for item in unwrapped if isinstance(item, dict)]
        if isinstance(unwrapped, list)
        else unwrapped
    )
    return _normalize_transaction_or_business_nodes(
        tx_nodes_bare,
        explicit_standard=explicit_standard,
        explicit_transaction_type=explicit_transaction_type,
    )
