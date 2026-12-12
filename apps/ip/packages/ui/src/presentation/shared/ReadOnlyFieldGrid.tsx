import { CopyableIdPill, formatUtcTimestamp, StatusBadge, StatusTone } from '@soopa/ui';
import { AlertTriangle } from 'lucide-react';
import React from 'react';

export interface ReadOnlyFieldItem {
  readonly key: string;
  readonly label: string;
  readonly value: React.ReactNode;
  readonly badge?: React.ReactNode;
  readonly title?: string;
  readonly errors?: readonly string[];
}

export function ReadOnlyFieldGrid({
  items,
}: {
  readonly items: readonly ReadOnlyFieldItem[];
}): React.JSX.Element {
  return (
    <div className="grid grid-cols-2 gap-x-5 gap-y-4 lg:grid-cols-3">
      {items.map((item) => {
        const hasError = (item.errors?.length ?? 0) > 0;
        return (
          <div key={item.key} className="min-w-0 space-y-1.5">
            <div className="flex min-w-0 items-center gap-1.5">
              <span
                className={`truncate text-xs font-medium ${
                  hasError ? 'text-destructive' : 'text-muted-foreground'
                }`}
                title={item.title}
              >
                {item.label}
              </span>
              {item.badge}
            </div>
            <div
              className={`flex min-h-9 min-w-0 items-center rounded-md border px-3 py-1.5 text-sm text-foreground ${
                hasError ? 'border-destructive/40 bg-destructive/5' : 'border-border/80 bg-muted/40'
              }`}
            >
              <div className="w-full min-w-0">{item.value}</div>
            </div>
            {hasError && item.errors ? (
              <div className="space-y-1 pt-0.5">
                {item.errors.map((errMsg, idx) => (
                  <div
                    key={`${item.key}-err-${idx}`}
                    className="flex items-start gap-1.5 text-xs font-medium text-destructive"
                  >
                    <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{errMsg}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

const HEALTHY_VALUE_SET = new Set([
  'ACTIVE',
  'DELIVERED',
  'PROCESSED',
  'COMPLETED',
  'SUCCEEDED',
  'PAID',
  'OPEN',
  'VALID',
  'VALIDATED',
]);

const WARNING_VALUE_SET = new Set([
  'PENDING',
  'RETRY_SCHEDULED',
  'PROCESSING',
  'IN_PROGRESS',
  'PAUSED',
  'DRAFT',
  'ESTIMATED',
]);

const CRITICAL_VALUE_SET = new Set([
  'FAILED',
  'REJECTED',
  'DEAD_LETTERED',
  'ERROR',
  'CANCELLED',
  'VOID',
  'SUSPENDED',
]);

const SOOPA_PREFIX_ID_REGEX =
  /^(?:conn|trc|rec|srun|stch|ent|norm|rep|inb|out|ten|usr)_[a-zA-Z0-9_-]{8,}$/;

export function formatRecordValueNode(val: unknown): React.JSX.Element {
  if (val === null || val === undefined || val === '') {
    return <span className="text-sm text-muted-foreground/60">—</span>;
  }
  if (typeof val === 'boolean') {
    return (
      <StatusBadge
        label={val ? 'TRUE' : 'FALSE'}
        tone={val ? StatusTone.HEALTHY : StatusTone.NEUTRAL}
      />
    );
  }
  if (typeof val === 'number') {
    return (
      <span className="font-mono text-sm font-medium tabular-nums text-foreground">
        {val.toLocaleString(undefined, { maximumFractionDigits: 4 })}
      </span>
    );
  }
  if (typeof val === 'string') {
    const trimmed = val.trim();
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(trimmed)) {
      return (
        <span className="font-mono text-sm tabular-nums text-foreground" title={trimmed}>
          {formatUtcTimestamp(trimmed)}
        </span>
      );
    }
    const upper = trimmed.toUpperCase();
    if (trimmed.length <= 24 && /^[A-Z0-9_-]+$/.test(upper)) {
      if (HEALTHY_VALUE_SET.has(upper)) {
        return <StatusBadge label={upper} tone={StatusTone.HEALTHY} />;
      }
      if (WARNING_VALUE_SET.has(upper)) {
        return <StatusBadge label={upper} tone={StatusTone.WARNING} />;
      }
      if (CRITICAL_VALUE_SET.has(upper)) {
        return <StatusBadge label={upper} tone={StatusTone.CRITICAL} />;
      }
    }
    if (
      (trimmed.length >= 36 && /^[a-f0-9-]+$/i.test(trimmed)) ||
      SOOPA_PREFIX_ID_REGEX.test(trimmed)
    ) {
      return <CopyableIdPill value={trimmed} truncateLength={18} />;
    }
    return <span className="break-words text-sm font-medium text-foreground">{val}</span>;
  }
  return <span className="break-all font-mono text-xs text-foreground">{JSON.stringify(val)}</span>;
}
