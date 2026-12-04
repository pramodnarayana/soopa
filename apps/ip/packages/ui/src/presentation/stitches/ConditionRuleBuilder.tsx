import {
  Button,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { Filter, FolderPlus, Plus, Trash2 } from 'lucide-react';
import React, { useEffect, useRef, useState } from 'react';
import { FilterOperator, type FilterOperatorValue } from '../../domain/enums';
import {
  type ConditionGroup,
  type FilterPredicate,
  formatStitchConditionSummary,
  isConditionGroup,
  isFilterPredicate,
  type StitchCondition,
} from '../../domain/stitch';

const MAX_BUILDER_DEPTH = 4;

type GroupCombinator = 'all' | 'any' | 'not';

const OPERATOR_LABELS: Readonly<Record<FilterOperatorValue, string>> = {
  [FilterOperator.EQ]: 'equals (=)',
  [FilterOperator.NEQ]: 'not equals (!=)',
  [FilterOperator.GT]: 'greater than (>)',
  [FilterOperator.GTE]: 'greater or equal (>=)',
  [FilterOperator.LT]: 'less than (<)',
  [FilterOperator.LTE]: 'less or equal (<=)',
  [FilterOperator.IN]: 'in list',
  [FilterOperator.NOT_IN]: 'not in list',
  [FilterOperator.CONTAINS]: 'contains',
  [FilterOperator.STARTS_WITH]: 'starts with',
  [FilterOperator.EXISTS]: 'exists',
  [FilterOperator.IS_NON_EMPTY]: 'is non-empty',
};

const ALL_OPERATORS: readonly FilterOperatorValue[] = [
  FilterOperator.EQ,
  FilterOperator.NEQ,
  FilterOperator.GT,
  FilterOperator.GTE,
  FilterOperator.LT,
  FilterOperator.LTE,
  FilterOperator.IN,
  FilterOperator.NOT_IN,
  FilterOperator.CONTAINS,
  FilterOperator.STARTS_WITH,
  FilterOperator.EXISTS,
  FilterOperator.IS_NON_EMPTY,
];

const STRICT_NUMBER_PATTERN = /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;

function isUnaryOperator(op: FilterOperatorValue): boolean {
  return op === FilterOperator.EXISTS || op === FilterOperator.IS_NON_EMPTY;
}

function isStringOnlyOperator(op: FilterOperatorValue): boolean {
  return op === FilterOperator.STARTS_WITH;
}

function isListOperator(op: FilterOperatorValue): boolean {
  return op === FilterOperator.IN || op === FilterOperator.NOT_IN;
}

function createEmptyPredicate(): FilterPredicate {
  return { field: '', op: FilterOperator.EQ, value: '' };
}

function parseScalarValue(raw: string): unknown {
  const trimmed = raw.trim();
  if (trimmed === 'true') return true;
  if (trimmed === 'false') return false;
  if (trimmed === 'null') return null;
  if (STRICT_NUMBER_PATTERN.test(trimmed)) {
    return Number(trimmed);
  }
  return raw;
}

function parseInputValue(raw: string, op: FilterOperatorValue): unknown {
  if (isUnaryOperator(op)) {
    return null;
  }
  if (isStringOnlyOperator(op)) {
    return raw;
  }
  if (isListOperator(op)) {
    return raw
      .split(',')
      .map((item) => item.trim())
      .filter((item) => item.length > 0)
      .map(parseScalarValue);
  }
  return parseScalarValue(raw);
}

function formatInputValue(value: unknown, op: FilterOperatorValue): string {
  if (isUnaryOperator(op) || value === null || value === undefined) {
    return '';
  }
  if (Array.isArray(value)) {
    return value.map((item) => String(item)).join(', ');
  }
  return String(value);
}

function normalizeConditionToGroup(raw: StitchCondition | null | undefined): ConditionGroup | null {
  if (!raw) {
    return null;
  }
  if (isFilterPredicate(raw)) {
    return { all: [raw] };
  }
  if (isConditionGroup(raw)) {
    return raw;
  }
  return null;
}

function getGroupCombinator(group: ConditionGroup): GroupCombinator {
  if (group.any !== undefined) return 'any';
  if (group.not !== undefined) return 'not';
  return 'all';
}

function getGroupChildren(group: ConditionGroup): readonly StitchCondition[] {
  if (group.all !== undefined) return group.all;
  if (group.any !== undefined) return group.any;
  if (group.not !== undefined) return [group.not];
  return [];
}

function buildGroupFromChildren(
  combinator: GroupCombinator,
  children: readonly StitchCondition[],
): ConditionGroup {
  if (combinator === 'not') {
    const inner = children[0] ?? createEmptyPredicate();
    return { not: inner };
  }
  if (combinator === 'any') {
    return { any: children };
  }
  return { all: children };
}

/**
 * Strips incomplete predicates (empty field) before submitting to the Control Plane API.
 * Returns `null` when no valid rules remain.
 */
export function sanitizeConditionForWire(
  condition: StitchCondition | null | undefined,
): StitchCondition | null {
  if (!condition) {
    return null;
  }
  if (isFilterPredicate(condition)) {
    const field = condition.field.trim();
    if (!field) {
      return null;
    }
    return {
      field,
      op: condition.op,
      value: isUnaryOperator(condition.op) ? null : (condition.value ?? null),
    };
  }
  if (isConditionGroup(condition)) {
    if (condition.all !== undefined) {
      const cleaned = condition.all
        .map((child) => sanitizeConditionForWire(child))
        .filter((item): item is StitchCondition => item !== null);
      return cleaned.length > 0 ? { all: cleaned } : null;
    }
    if (condition.any !== undefined) {
      const cleaned = condition.any
        .map((child) => sanitizeConditionForWire(child))
        .filter((item): item is StitchCondition => item !== null);
      return cleaned.length > 0 ? { any: cleaned } : null;
    }
    if (condition.not !== undefined) {
      const cleaned = sanitizeConditionForWire(condition.not);
      return cleaned ? { not: cleaned } : null;
    }
  }
  return null;
}

function PredicateRow({
  predicate,
  index,
  onChange,
  onRemove,
}: {
  readonly predicate: FilterPredicate;
  readonly index: number;
  readonly onChange: (next: FilterPredicate) => void;
  readonly onRemove: () => void;
}): React.JSX.Element {
  const op = predicate.op;
  const hideValue = isUnaryOperator(op);
  const [draftText, setDraftText] = useState<string>(() => formatInputValue(predicate.value, op));
  const lastEmittedPredicateRef = useRef<FilterPredicate>(predicate);

  useEffect(() => {
    if (predicate !== lastEmittedPredicateRef.current) {
      lastEmittedPredicateRef.current = predicate;
      setDraftText(formatInputValue(predicate.value, op));
    }
  }, [predicate, op]);

  const emitPredicate = (next: FilterPredicate): void => {
    lastEmittedPredicateRef.current = next;
    onChange(next);
  };

  const handleOperatorChange = (nextOpRaw: string): void => {
    const nextOp = ALL_OPERATORS.find((candidate) => candidate === nextOpRaw);
    if (!nextOp) return;
    if (isUnaryOperator(nextOp)) {
      setDraftText('');
      emitPredicate({ ...predicate, op: nextOp, value: null });
      return;
    }
    const coerced = parseInputValue(draftText, nextOp);
    emitPredicate({ ...predicate, op: nextOp, value: coerced });
  };

  const handleValueTextChange = (rawText: string): void => {
    setDraftText(rawText);
    const parsed = parseInputValue(rawText, op);
    emitPredicate({ ...predicate, value: parsed });
  };

  return (
    <div className="grid grid-cols-1 gap-2 rounded-lg border border-border bg-card p-2.5 sm:grid-cols-12 sm:items-center">
      <div className="sm:col-span-4">
        <Input
          value={predicate.field}
          onChange={(e) => emitPredicate({ ...predicate, field: e.target.value })}
          placeholder="payload field (e.g. status or items.length)"
          aria-label={`Condition field ${index + 1}`}
          className="h-8 font-mono text-xs"
        />
      </div>

      <div className="sm:col-span-3">
        <Select value={op} onValueChange={handleOperatorChange}>
          <SelectTrigger aria-label={`Condition operator ${index + 1}`} className="h-8 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {ALL_OPERATORS.map((operatorKey) => (
              <SelectItem key={operatorKey} value={operatorKey}>
                {OPERATOR_LABELS[operatorKey]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="sm:col-span-4">
        {hideValue ? (
          <div className="flex h-8 items-center rounded-md border border-dashed border-border px-2.5 text-xs text-muted-foreground">
            No value needed
          </div>
        ) : (
          <Input
            value={draftText}
            onChange={(e) => handleValueTextChange(e.target.value)}
            placeholder={isListOperator(op) ? 'val1, val2, val3' : 'value (e.g. APPROVED or 100)'}
            aria-label={`Condition value ${index + 1}`}
            className="h-8 font-mono text-xs"
          />
        )}
      </div>

      <div className="flex justify-end sm:col-span-1">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onRemove}
          aria-label={`Remove condition rule ${index + 1}`}
          className="h-8 w-8 p-0 text-muted-foreground hover:text-destructive"
        >
          <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  );
}

function ConditionGroupEditor({
  group,
  depth,
  onChange,
  onRemove,
}: {
  readonly group: ConditionGroup;
  readonly depth: number;
  readonly onChange: (next: ConditionGroup) => void;
  readonly onRemove?: () => void;
}): React.JSX.Element {
  const combinator = getGroupCombinator(group);
  const children = getGroupChildren(group);
  const canNest = depth < MAX_BUILDER_DEPTH;
  const canAddMultiple = combinator !== 'not' || children.length === 0;
  const canWrapNotPredicate =
    combinator === 'not' && canNest && children.length === 1 && isFilterPredicate(children[0]);

  const updateChild = (idx: number, nextChild: StitchCondition): void => {
    const nextChildren = children.map((child, i) => (i === idx ? nextChild : child));
    onChange(buildGroupFromChildren(combinator, nextChildren));
  };

  const removeChild = (idx: number): void => {
    const nextChildren = children.filter((_, i) => i !== idx);
    onChange(buildGroupFromChildren(combinator, nextChildren));
  };

  const addPredicate = (): void => {
    onChange(buildGroupFromChildren(combinator, [...children, createEmptyPredicate()]));
  };

  const addNestedGroup = (): void => {
    const nested: ConditionGroup = { any: [createEmptyPredicate()] };
    onChange(buildGroupFromChildren(combinator, [...children, nested]));
  };

  const wrapNotChildInGroup = (): void => {
    const currentChild = children[0] ?? createEmptyPredicate();
    onChange({ not: { all: [currentChild] } });
  };

  const handleCombinatorChange = (nextCombinator: string): void => {
    const typed: GroupCombinator | null =
      nextCombinator === 'all' || nextCombinator === 'any' || nextCombinator === 'not'
        ? nextCombinator
        : null;
    if (!typed || typed === combinator) return;

    if (typed === 'not') {
      if (children.length > 1) {
        const wrapped: ConditionGroup =
          combinator === 'any' ? { any: children } : { all: children };
        onChange({ not: wrapped });
        return;
      }
      onChange({ not: children[0] ?? createEmptyPredicate() });
      return;
    }

    // Switching from NOT -> ALL/ANY: unwrap inner group if matching or preserve children
    if (combinator === 'not' && children.length === 1 && isConditionGroup(children[0])) {
      const innerChildren = getGroupChildren(children[0]);
      onChange(
        buildGroupFromChildren(
          typed,
          innerChildren.length > 0 ? innerChildren : [createEmptyPredicate()],
        ),
      );
      return;
    }

    const baseChildren = children.length > 0 ? children : [createEmptyPredicate()];
    onChange(buildGroupFromChildren(typed, baseChildren));
  };

  return (
    <div
      className={
        depth === 0
          ? 'space-y-3 rounded-lg border border-border bg-muted/20 p-3.5'
          : 'space-y-2.5 rounded-lg border border-dashed border-border bg-muted/40 p-3'
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-muted-foreground">Match</span>
          <div className="w-40">
            <Select value={combinator} onValueChange={handleCombinatorChange}>
              <SelectTrigger
                aria-label={`Condition group combinator depth ${depth}`}
                className="h-8 text-xs"
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">ALL rules (AND)</SelectItem>
                <SelectItem value="any">ANY rule (OR)</SelectItem>
                <SelectItem value="not">NOT (Negate)</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {canAddMultiple ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={addPredicate}
              className="h-7 gap-1 px-2 text-xs"
            >
              <Plus aria-hidden="true" className="h-3 w-3" />
              <span>Add Rule</span>
            </Button>
          ) : null}
          {canNest && canAddMultiple ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={addNestedGroup}
              className="h-7 gap-1 px-2 text-xs"
            >
              <FolderPlus aria-hidden="true" className="h-3 w-3" />
              <span>Add Group</span>
            </Button>
          ) : null}
          {canWrapNotPredicate ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={wrapNotChildInGroup}
              className="h-7 gap-1 px-2 text-xs"
            >
              <FolderPlus aria-hidden="true" className="h-3 w-3" />
              <span>Wrap in Group</span>
            </Button>
          ) : null}
          {onRemove ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={onRemove}
              aria-label={`Remove nested group depth ${depth}`}
              className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive"
            >
              <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          ) : null}
        </div>
      </div>

      <div className="space-y-2">
        {children.length === 0 ? (
          <div className="rounded-md border border-dashed border-border bg-card/60 px-3 py-2 text-xs text-muted-foreground">
            Empty group — add a rule below or remove the filter to match all events.
          </div>
        ) : (
          children.map((child, idx) =>
            isFilterPredicate(child) ? (
              <PredicateRow
                key={`pred-${depth}-${idx}`}
                predicate={child}
                index={idx}
                onChange={(next) => updateChild(idx, next)}
                onRemove={() => removeChild(idx)}
              />
            ) : (
              <ConditionGroupEditor
                key={`grp-${depth}-${idx}`}
                group={child}
                depth={depth + 1}
                onChange={(next) => updateChild(idx, next)}
                onRemove={() => removeChild(idx)}
              />
            ),
          )
        )}
      </div>
    </div>
  );
}

export interface ConditionRuleBuilderProps {
  readonly value: StitchCondition | null;
  readonly onChange: (next: StitchCondition | null) => void;
}

export function ConditionRuleBuilder({
  value,
  onChange,
}: ConditionRuleBuilderProps): React.JSX.Element {
  const rootGroup = normalizeConditionToGroup(value);
  const sanitizedPreview = sanitizeConditionForWire(rootGroup);

  const handleEnableFilter = (): void => {
    onChange({ all: [createEmptyPredicate()] });
  };

  const handleClearFilter = (): void => {
    onChange(null);
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Filter aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
          <span className="text-sm font-medium text-foreground">Routing Condition Rules</span>
          <StatusBadge
            label={sanitizedPreview ? 'Filtered' : 'All Events'}
            tone={sanitizedPreview ? StatusTone.REPLAY : StatusTone.NEUTRAL}
          />
        </div>
        {rootGroup ? (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={handleClearFilter}
            className="h-7 px-2 text-xs text-muted-foreground hover:text-destructive"
          >
            Clear Filter
          </Button>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleEnableFilter}
            className="h-7 gap-1 px-2.5 text-xs"
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Add Filter Condition</span>
          </Button>
        )}
      </div>

      {rootGroup ? (
        <>
          <ConditionGroupEditor
            group={rootGroup}
            depth={0}
            onChange={(nextGroup) => onChange(nextGroup)}
          />
          {sanitizedPreview ? (
            <div className="rounded-md border border-border bg-muted/30 px-3 py-1.5 font-mono text-xs text-muted-foreground">
              Rule Preview:{' '}
              <span className="text-foreground">
                {formatStitchConditionSummary(sanitizedPreview)}
              </span>
            </div>
          ) : null}
        </>
      ) : (
        <div className="rounded-lg border border-dashed border-border bg-muted/15 px-4 py-3 text-xs text-muted-foreground">
          No routing filter configured — every canonical event matching the event type will invoke
          this handler.
        </div>
      )}
    </div>
  );
}
