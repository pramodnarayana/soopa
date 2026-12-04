"""Pure domain declarative Stitch condition tree (recursive all/any/not + 12 typed operators)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.exceptions import IpError, IpErrorCode, Result


class FilterOperator(StrEnum):
    """Typed declarative filter operators evaluated in pure Python (zero eval/exec)."""

    EQ = "EQ"
    NEQ = "NEQ"
    IN = "IN"
    NOT_IN = "NOT_IN"
    GT = "GT"
    GTE = "GTE"
    LT = "LT"
    LTE = "LTE"
    CONTAINS = "CONTAINS"
    STARTS_WITH = "STARTS_WITH"
    EXISTS = "EXISTS"
    IS_NON_EMPTY = "IS_NON_EMPTY"


@dataclass(frozen=True)
class FilterMismatchReason:
    """First-class mismatch explanation recorded in ip_stitch_routing_decisions."""

    field: str
    op: FilterOperator
    expected: JsonValue
    actual: JsonValue
    detail: str


@dataclass(frozen=True)
class FilterPredicate:
    """Declarative single-field predicate evaluated against a canonical event payload."""

    field: str
    op: FilterOperator
    value: JsonValue = None

    def to_dict(self) -> JsonDict:
        return {
            "field": self.field,
            "op": self.op.value,
            "value": self.value,
        }

    @classmethod
    def from_dict(cls, raw: JsonDict) -> Result[FilterPredicate, IpError]:
        raw_field = raw.get("field")
        raw_op = raw.get("op")
        if not isinstance(raw_field, str) or not raw_field.strip():
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message="FilterPredicate 'field' must be a non-empty string.",
                )
            )
        if not isinstance(raw_op, str):
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message="FilterPredicate 'op' must be a string.",
                )
            )
        try:
            op = FilterOperator(raw_op)
        except ValueError:
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=f"Unsupported FilterOperator: '{raw_op}'.",
                )
            )
        return Result.ok(cls(field=raw_field.strip(), op=op, value=raw.get("value")))


MAX_CONDITION_DEPTH = 16


@dataclass(frozen=True)
class ConditionGroup:
    """Recursive boolean rule node supporting nested all (AND), any (OR), and not (NOT) groups.

    Exactly one of `all`, `any`, or `not_` should be set. Using `None` vs empty tuple preserves
    exact boolean identities: `ConditionGroup(all=())` is True; `ConditionGroup(any=())` is False.
    """

    all: tuple[StitchCondition, ...] | None = None
    any: tuple[StitchCondition, ...] | None = None
    not_: StitchCondition | None = None

    def __post_init__(self) -> None:
        set_count = sum(x is not None for x in (self.all, self.any, self.not_))
        if set_count > 1:
            raise ValueError("ConditionGroup must specify at most one of 'all', 'any', or 'not_'.")

    def to_dict(self) -> JsonDict:
        if self.all is not None:
            items: list[JsonValue] = [c.to_dict() for c in self.all]
            return {"all": items}
        if self.any is not None:
            items_any: list[JsonValue] = [c.to_dict() for c in self.any]
            return {"any": items_any}
        if self.not_ is not None:
            return {"not": self.not_.to_dict()}
        return {"all": []}

    @classmethod
    def from_dict(cls, raw: JsonDict, *, _depth: int = 0) -> Result[StitchCondition, IpError]:
        if _depth > MAX_CONDITION_DEPTH:
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=(
                        f"Condition tree exceeds maximum nesting depth ({MAX_CONDITION_DEPTH})."
                    ),
                )
            )
        if "field" in raw or "op" in raw:
            if any(k in raw for k in ("all", "any", "not")):
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message="Condition node cannot mix predicate ('field'/'op') with group ('all'/'any'/'not').",
                    )
                )
            pred_res = FilterPredicate.from_dict(raw)
            return (
                Result.err(pred_res.unwrap_err())
                if pred_res.is_err
                else Result.ok(pred_res.unwrap())
            )
        present_ops = [k for k in ("all", "any", "not") if k in raw]
        if len(present_ops) != 1:
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message="Condition node must contain exactly one of 'field'+'op', 'all', 'any', or 'not'.",
                )
            )
        op_key = present_ops[0]
        if op_key in ("all", "any"):
            return _parse_group_branch(raw.get(op_key), branch=op_key, depth=_depth + 1)
        return _parse_not_branch(raw.get("not"), depth=_depth + 1)


StitchCondition = FilterPredicate | ConditionGroup


def _parse_group_branch(
    raw_list: JsonValue,
    *,
    branch: str,
    depth: int,
) -> Result[StitchCondition, IpError]:
    if not isinstance(raw_list, list):
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=f"ConditionGroup '{branch}' must be a list.",
            )
        )
    parsed = _parse_condition_list(raw_list, depth=depth)
    if parsed.is_err:
        return Result.err(parsed.unwrap_err())
    return Result.ok(
        ConditionGroup(all=parsed.unwrap())
        if branch == "all"
        else ConditionGroup(any=parsed.unwrap())
    )


def _parse_not_branch(raw_not: JsonValue, *, depth: int) -> Result[StitchCondition, IpError]:
    if not isinstance(raw_not, dict):
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message="ConditionGroup 'not' must be a JSON object.",
            )
        )
    inner_res = ConditionGroup.from_dict(raw_not, _depth=depth)
    if inner_res.is_err:
        return Result.err(inner_res.unwrap_err())
    return Result.ok(ConditionGroup(not_=inner_res.unwrap()))


def _parse_condition_list(
    raw_list: list[JsonValue],
    *,
    depth: int,
) -> Result[tuple[StitchCondition, ...], IpError]:
    items: list[StitchCondition] = []
    for entry in raw_list:
        if not isinstance(entry, dict):
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message="Every element inside a ConditionGroup list must be a JSON object.",
                )
            )
        parsed = ConditionGroup.from_dict(entry, _depth=depth)
        if parsed.is_err:
            return Result.err(parsed.unwrap_err())
        items.append(parsed.unwrap())
    return Result.ok(tuple(items))


def _resolve_field_path(payload: JsonDict, path: str) -> tuple[bool, JsonValue]:
    """Resolve dot-path without reflection.

    An explicit dict key (e.g. `package.length`) ALWAYS takes precedence over the
    `.length` virtual property, which falls back to `len(current)` for lists/strings
    (or dicts lacking a literal `'length'` key).
    """
    segments = [seg for seg in path.split(".") if seg]
    if not segments:
        return False, None

    current: JsonValue = payload
    for idx, seg in enumerate(segments):
        is_last = idx == len(segments) - 1
        if isinstance(current, dict) and seg in current:
            current = current[seg]
            continue
        if is_last and seg == "length" and isinstance(current, (list, str, dict)):
            return True, len(current)
        return False, None
    return True, current


def _to_number(val: JsonValue) -> int | float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    return None


def _compare_numeric(op: FilterOperator, actual: JsonValue, expected: JsonValue) -> bool:
    actual_num = _to_number(actual)
    expected_num = _to_number(expected)
    if actual_num is None or expected_num is None:
        return False
    if op == FilterOperator.GT:
        return actual_num > expected_num
    if op == FilterOperator.GTE:
        return actual_num >= expected_num
    if op == FilterOperator.LT:
        return actual_num < expected_num
    return actual_num <= expected_num


def _matches_equality(actual: JsonValue, expected: JsonValue) -> bool:
    if isinstance(expected, bool):
        return isinstance(actual, bool) and actual == expected
    if isinstance(expected, (int, float)):
        return not isinstance(actual, bool) and actual == expected
    return actual == expected


def _is_non_empty(exists: bool, actual: JsonValue) -> bool:
    if not exists or actual is None:
        return False
    if isinstance(actual, str):
        return bool(actual.strip())
    if isinstance(actual, (list, dict)):
        return len(actual) > 0
    return True


def _matches_string_or_collection(
    op: FilterOperator,
    actual: JsonValue,
    expected: JsonValue,
) -> bool:
    if op == FilterOperator.CONTAINS:
        if isinstance(actual, str) and isinstance(expected, str):
            return expected in actual
        if isinstance(actual, list):
            return any(_matches_equality(item, expected) for item in actual)
        return False
    if op == FilterOperator.STARTS_WITH:
        return isinstance(actual, str) and isinstance(expected, str) and actual.startswith(expected)
    return _compare_numeric(op, actual, expected)


def _evaluate_single_predicate(predicate: FilterPredicate, payload: JsonDict) -> bool:
    exists, actual = _resolve_field_path(payload, predicate.field)
    op = predicate.op
    expected = predicate.value

    if op == FilterOperator.EXISTS:
        return exists if (expected is not False) else (not exists)
    if op == FilterOperator.IS_NON_EMPTY:
        return _is_non_empty(exists, actual)
    if not exists:
        return False
    if op == FilterOperator.EQ:
        return _matches_equality(actual, expected)
    if op == FilterOperator.NEQ:
        return not _matches_equality(actual, expected)
    if op == FilterOperator.IN:
        return isinstance(expected, list) and any(
            _matches_equality(actual, candidate) for candidate in expected
        )
    if op == FilterOperator.NOT_IN:
        return isinstance(expected, list) and not any(
            _matches_equality(actual, candidate) for candidate in expected
        )
    return _matches_string_or_collection(op, actual, expected)


def _evaluate_any_group(
    children: tuple[StitchCondition, ...],
    payload: JsonDict,
    *,
    depth: int,
) -> Result[bool, FilterMismatchReason]:
    if not children:
        return Result.err(
            FilterMismatchReason(
                field="any",
                op=FilterOperator.EXISTS,
                expected=True,
                actual=False,
                detail="Empty ANY condition group never matches (disjunction identity is False).",
            )
        )
    reasons: list[str] = []
    last_mismatch: FilterMismatchReason | None = None
    for child in children:
        res = evaluate_condition(child, payload, _depth=depth)
        if res.is_ok:
            return Result.ok(True)
        last_mismatch = res.unwrap_err()
        reasons.append(last_mismatch.detail)
    if last_mismatch is not None:
        return Result.err(
            FilterMismatchReason(
                field=last_mismatch.field,
                op=last_mismatch.op,
                expected=last_mismatch.expected,
                actual=last_mismatch.actual,
                detail=f"None of ANY branches matched: {'; '.join(reasons)}",
            )
        )
    return Result.err(
        FilterMismatchReason(
            field="any",
            op=FilterOperator.EXISTS,
            expected=True,
            actual=False,
            detail="None of ANY branches matched.",
        )
    )


def evaluate_condition(
    condition: StitchCondition,
    payload: JsonDict,
    *,
    _depth: int = 0,
) -> Result[bool, FilterMismatchReason]:
    """Evaluate a FilterPredicate or recursive ConditionGroup (all/any/not) with zero exceptions."""
    if _depth > MAX_CONDITION_DEPTH:
        return Result.err(
            FilterMismatchReason(
                field="condition",
                op=FilterOperator.LTE,
                expected=MAX_CONDITION_DEPTH,
                actual=_depth,
                detail=f"Condition tree exceeded maximum depth ({MAX_CONDITION_DEPTH}).",
            )
        )
    if isinstance(condition, FilterPredicate):
        if _evaluate_single_predicate(condition, payload):
            return Result.ok(True)
        _, actual = _resolve_field_path(payload, condition.field)
        return Result.err(
            FilterMismatchReason(
                field=condition.field,
                op=condition.op,
                expected=condition.value,
                actual=actual,
                detail=(
                    f"Predicate '{condition.field} {condition.op.value} {condition.value}' "
                    f"failed (actual={actual!r})."
                ),
            )
        )

    if condition.all is not None:
        for child in condition.all:
            res = evaluate_condition(child, payload, _depth=_depth + 1)
            if res.is_err:
                return res
        return Result.ok(True)

    if condition.any is not None:
        return _evaluate_any_group(condition.any, payload, depth=_depth + 1)

    if condition.not_ is not None:
        inner = evaluate_condition(condition.not_, payload, _depth=_depth + 1)
        if inner.is_err:
            return Result.ok(True)
        return Result.err(
            FilterMismatchReason(
                field="not",
                op=FilterOperator.NEQ,
                expected=False,
                actual=True,
                detail="NOT condition failed because inner condition matched.",
            )
        )

    return Result.ok(True)


__all__ = [
    "MAX_CONDITION_DEPTH",
    "ConditionGroup",
    "FilterMismatchReason",
    "FilterOperator",
    "FilterPredicate",
    "StitchCondition",
    "evaluate_condition",
]
