import { Badge, DataTable, FormSection, StatusBadge, StatusTone } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import React from 'react';
import type { NormalizationRejection, ReplicaRejection } from '../../domain/trace';

export interface ValidationIssueRow {
  readonly id: string;
  readonly stage: string;
  readonly code: string;
  readonly fieldPath: string | null;
  readonly detail: string;
}

export function buildValidationIssueRows(
  replicaRejections: readonly ReplicaRejection[],
  normalizationRejections: readonly NormalizationRejection[],
): readonly ValidationIssueRow[] {
  return [
    ...replicaRejections.map((rej) => ({
      id: rej.id,
      stage: 'Extraction',
      code: rej.reason,
      fieldPath: `index[${rej.recordIndex}]`,
      detail: rej.detail,
    })),
    ...normalizationRejections.map((rej) => ({
      id: rej.id,
      stage: 'Normalization',
      code: rej.reasonCode,
      fieldPath: rej.fieldPath,
      detail: rej.detail,
    })),
  ];
}

const VALIDATION_ISSUE_COLUMNS: readonly ColumnDef<ValidationIssueRow, unknown>[] = [
  {
    id: 'stage',
    header: 'Stage',
    size: 130,
    cell: ({ row }) => (
      <Badge variant="outline" className="text-[11px]">
        {row.original.stage}
      </Badge>
    ),
  },
  {
    id: 'code',
    header: 'Reason',
    size: 180,
    cell: ({ row }) => <StatusBadge label={row.original.code} tone={StatusTone.CRITICAL} />,
  },
  {
    id: 'field',
    header: 'Field',
    size: 170,
    cell: ({ row }) =>
      row.original.fieldPath ? (
        <span className="font-mono text-xs text-foreground">{row.original.fieldPath}</span>
      ) : (
        <span className="text-xs text-muted-foreground">—</span>
      ),
  },
  {
    id: 'detail',
    header: 'Detail',
    cell: ({ row }) => <span className="text-xs text-foreground">{row.original.detail}</span>,
  },
];

export function ValidationIssuesSection({
  issues,
  title = 'Validation Issues',
  description,
}: {
  readonly issues: readonly ValidationIssueRow[];
  readonly title?: string;
  readonly description?: string;
}): React.JSX.Element | null {
  if (issues.length === 0) {
    return null;
  }
  return (
    <FormSection
      title={title}
      description={description}
      actions={
        <Badge variant="destructive" className="font-mono text-[11px]">
          {issues.length} {issues.length === 1 ? 'issue' : 'issues'}
        </Badge>
      }
    >
      <DataTable
        variant="grid"
        data={issues}
        columns={VALIDATION_ISSUE_COLUMNS}
        getRowId={(r) => r.id}
        ariaLabel="Validation issues"
        emptyTitle="No validation issues."
        pageSize={25}
      />
    </FormSection>
  );
}
