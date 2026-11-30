"""Pure Domain Value Objects & Evaluator for InboundRoute Content Match Rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, TypeAlias

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.json_extractor import GenericJsonExtractor
from seedwork.utils import trim

from edi.domain.exceptions import EdiRoutingError, InvalidContentMatchRuleEdiError
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.enums import ContentMatchRuleType

__all__ = [
    "ContentMatchRule",
    "JsonPathRule",
    "SegmentQualifierRule",
    "matches_content_rule",
    "normalize_rule_transaction_type",
    "parse_content_match_rule",
    "validate_content_match_rule",
]


def _norm(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip().upper()
    return stripped or None


def normalize_rule_transaction_type(value: str | None) -> str:
    if value is None:
        return WILDCARD_TRANSACTION_TYPE
    stripped = value.strip()
    if not stripped or stripped == WILDCARD_TRANSACTION_TYPE:
        return WILDCARD_TRANSACTION_TYPE
    return stripped.upper()


def _as_optional_str(raw: Mapping[str, JsonValue], key: str) -> str | None:
    val = raw.get(key)
    if val is None:
        return None
    if isinstance(val, str):
        return trim(val)
    return str(val).strip() or None


@dataclass(frozen=True, kw_only=True)
class SegmentQualifierRule:
    """Segment/qualifier content rule matching parsed EDI JSON segments (e.g., L11/N1/REF)."""

    segment: str
    value_element: str
    equals: str
    transaction_type: str = WILDCARD_TRANSACTION_TYPE
    qualifier_element: str | None = None
    qualifier_value: str | None = None
    rule_type: Literal[ContentMatchRuleType.SEGMENT_QUALIFIER] = (
        ContentMatchRuleType.SEGMENT_QUALIFIER
    )

    def to_dict(self) -> JsonDict:
        data: JsonDict = {
            "rule_type": self.rule_type.value,
            "transaction_type": self.transaction_type,
            "segment": self.segment,
            "value_element": self.value_element,
            "equals": self.equals,
        }
        if self.qualifier_element is not None:
            data["qualifier_element"] = self.qualifier_element
        if self.qualifier_value is not None:
            data["qualifier_value"] = self.qualifier_value
        return data


@dataclass(frozen=True, kw_only=True)
class JsonPathRule:
    """Advanced JSONPath content rule matching arbitrary paths in parsed EDI JSON."""

    path: str
    equals: str
    transaction_type: str = WILDCARD_TRANSACTION_TYPE
    rule_type: Literal[ContentMatchRuleType.JSONPATH] = ContentMatchRuleType.JSONPATH

    def to_dict(self) -> JsonDict:
        return {
            "rule_type": self.rule_type.value,
            "transaction_type": self.transaction_type,
            "path": self.path,
            "equals": self.equals,
        }


ContentMatchRule: TypeAlias = SegmentQualifierRule | JsonPathRule


def _parse_segment_qualifier_rule(
    raw: Mapping[str, JsonValue],
) -> Result[SegmentQualifierRule, EdiRoutingError]:
    segment = _as_optional_str(raw, "segment")
    value_element = _as_optional_str(raw, "value_element")
    equals = _as_optional_str(raw, "equals")
    qualifier_element = _as_optional_str(raw, "qualifier_element")
    qualifier_value = _as_optional_str(raw, "qualifier_value")
    txn_type = normalize_rule_transaction_type(_as_optional_str(raw, "transaction_type"))

    if not segment or not value_element or not equals:
        return Result.fail(
            InvalidContentMatchRuleEdiError.with_message(
                "SEGMENT_QUALIFIER rule requires segment, value_element, and equals.",
                details={
                    "segment": segment,
                    "value_element": value_element,
                    "equals": equals,
                },
            )
        )
    if (qualifier_element is None) != (qualifier_value is None):
        return Result.fail(
            InvalidContentMatchRuleEdiError.with_message(
                "qualifier_element and qualifier_value must either both be set or both be omitted.",
                details={
                    "qualifier_element": qualifier_element,
                    "qualifier_value": qualifier_value,
                },
            )
        )
    return Result.ok(
        SegmentQualifierRule(
            transaction_type=txn_type,
            segment=segment.upper(),
            qualifier_element=qualifier_element.upper() if qualifier_element else None,
            qualifier_value=qualifier_value,
            value_element=value_element.upper(),
            equals=equals,
        )
    )


def _parse_jsonpath_rule(raw: Mapping[str, JsonValue]) -> Result[JsonPathRule, EdiRoutingError]:
    path = _as_optional_str(raw, "path")
    equals = _as_optional_str(raw, "equals")
    txn_type = normalize_rule_transaction_type(_as_optional_str(raw, "transaction_type"))
    if not path or not equals:
        return Result.fail(
            InvalidContentMatchRuleEdiError.with_message(
                "JSONPATH rule requires both path and equals.",
                details={"path": path, "equals": equals},
            )
        )
    if not path.startswith("$"):
        return Result.fail(
            InvalidContentMatchRuleEdiError.with_message(
                "JSONPATH rule path must start with '$'.",
                details={"path": path},
            )
        )
    return Result.ok(JsonPathRule(transaction_type=txn_type, path=path, equals=equals))


def parse_content_match_rule(
    raw: ContentMatchRule | Mapping[str, JsonValue] | None,
) -> Result[ContentMatchRule | None, EdiRoutingError]:
    """Parse and validate a raw mapping or typed ContentMatchRule into a canonical Value Object."""
    if raw is None:
        return Result.ok(None)
    if isinstance(raw, (SegmentQualifierRule, JsonPathRule)):
        return parse_content_match_rule(raw.to_dict())

    raw_type = _as_optional_str(raw, "rule_type")
    if not raw_type:
        return Result.fail(
            InvalidContentMatchRuleEdiError.with_message(
                "content_match_rule.rule_type is required."
            )
        )
    type_upper = raw_type.upper()
    if type_upper == ContentMatchRuleType.SEGMENT_QUALIFIER.value:
        return _parse_segment_qualifier_rule(raw)
    if type_upper == ContentMatchRuleType.JSONPATH.value:
        return _parse_jsonpath_rule(raw)
    return Result.fail(
        InvalidContentMatchRuleEdiError.with_message(
            f"Unsupported content_match_rule rule_type '{raw_type}'. "
            "Expected 'SEGMENT_QUALIFIER' or 'JSONPATH'.",
            details={"rule_type": raw_type},
        )
    )


def validate_content_match_rule(
    rule: ContentMatchRule | Mapping[str, JsonValue] | None,
) -> Result[ContentMatchRule | None, EdiRoutingError]:
    """Validate an optional ContentMatchRule Value Object."""
    return parse_content_match_rule(rule)


def _collect_segment_value(val: JsonValue, out: list[Mapping[str, JsonValue]]) -> None:
    if isinstance(val, dict):
        out.append(val)
    elif isinstance(val, list):
        out.extend(item for item in val if isinstance(item, dict))


def _iter_segment_objects(node: JsonValue, segment_name: str) -> list[Mapping[str, JsonValue]]:
    """Recursively collect every dict representing `segment_name` inside the parsed EDI JSON AST."""
    results: list[Mapping[str, JsonValue]] = []
    target = segment_name.upper()

    def _walk(current: JsonValue) -> None:
        if isinstance(current, dict):
            for key, val in current.items():
                if key.upper() == target:
                    _collect_segment_value(val, results)
                _walk(val)
        elif isinstance(current, list):
            for item in current:
                _walk(item)

    _walk(node)
    return results


def _lookup_element_case_insensitive(
    seg_obj: Mapping[str, JsonValue], element_key: str
) -> str | None:
    target = element_key.upper()
    for key, val in seg_obj.items():
        if key.upper() == target:
            if val is None:
                return None
            return str(val).strip().upper() or None
    return None


def _matches_segment_qualifier(
    rule: SegmentQualifierRule,
    payload: JsonValue,
) -> bool:
    expected = _norm(rule.equals)
    qual_expected = _norm(rule.qualifier_value)

    for seg_obj in _iter_segment_objects(payload, rule.segment):
        if rule.qualifier_element is not None:
            actual_qual = _lookup_element_case_insensitive(seg_obj, rule.qualifier_element)
            if actual_qual != qual_expected:
                continue
        actual_val = _lookup_element_case_insensitive(seg_obj, rule.value_element)
        if actual_val == expected:
            return True
    return False


def _matches_jsonpath(rule: JsonPathRule, payload: JsonValue) -> bool:
    expected = _norm(rule.equals)
    extracted = GenericJsonExtractor.extract_payload({"value": rule.path}, payload)
    raw_val = extracted.get("value")
    if isinstance(raw_val, list):
        return any(_norm(str(item)) == expected for item in raw_val if item is not None)
    if raw_val is None:
        return False
    return _norm(str(raw_val)) == expected


def matches_content_rule(
    rule: ContentMatchRule,
    *,
    transaction_type: str | None,
    payload: JsonValue,
) -> bool:
    """Evaluate a declarative ContentMatchRule against a parsed EDI JSON transaction."""
    if payload is None:
        return False
    if rule.transaction_type != WILDCARD_TRANSACTION_TYPE and _norm(transaction_type) != _norm(
        rule.transaction_type
    ):
        return False
    if isinstance(rule, SegmentQualifierRule):
        return _matches_segment_qualifier(rule, payload)
    return _matches_jsonpath(rule, payload)
