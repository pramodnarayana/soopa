import { Badge, DataTable, FormSection, StatusBadge, StatusTone } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import React, { useMemo } from 'react';
import type { ConnectionEntityField } from '../../domain/connection-entity';
import type { NormalizationRejection, NormalizedRecord } from '../../domain/trace';
import {
  formatRecordValueNode,
  ReadOnlyFieldGrid,
  type ReadOnlyFieldItem,
} from '../shared/ReadOnlyFieldGrid';
import {
  formatRecordFieldLabel,
  type NestedObjectSection,
  type ObjectArraySection,
  type PartitionedRecordData,
  partitionRecordAttributes,
  type RecordFieldEntry,
} from './record-detail-model';

export interface RecordDetailsPanelProps {
  readonly record: NormalizedRecord;
  readonly entityDisplayName: string;
  readonly fields?: readonly ConnectionEntityField[];
  readonly primaryKey?: readonly string[];
  readonly normalizationRejections?: readonly NormalizationRejection[];
}

function buildFieldGridItems(data: PartitionedRecordData): readonly ReadOnlyFieldItem[] {
  const scalarItems: ReadOnlyFieldItem[] = data.scalarFields.map((entry: RecordFieldEntry) => ({
    key: entry.path,
    label: entry.label,
    title: entry.key,
    badge: entry.isPrimaryKey ? (
      <span className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-brand-ink">
        PK
      </span>
    ) : undefined,
    value: formatRecordValueNode(entry.value),
    errors: entry.errors,
  }));

  const arrayItems: ReadOnlyFieldItem[] = data.primitiveArrays.map((arr) => ({
    key: arr.path,
    label: arr.label,
    title: arr.key,
    value: (
      <div className="flex flex-wrap gap-1.5 pt-0.5">
        {arr.values.map((val, idx) => (
          <Badge key={`${arr.path}-${idx}`} variant="secondary" className="font-mono text-xs">
            {val}
          </Badge>
        ))}
      </div>
    ),
  }));

  return [...scalarItems, ...arrayItems];
}

interface IndexedObjectRow {
  readonly __rowIndex: number;
  readonly raw: Record<string, unknown>;
}

function ChildItemsFormSection({
  section,
}: {
  readonly section: ObjectArraySection;
}): React.JSX.Element {
  const indexedRows = useMemo<readonly IndexedObjectRow[]>(
    () => section.rows.map((raw, idx) => ({ __rowIndex: idx, raw })),
    [section.rows],
  );

  const columns = useMemo<readonly ColumnDef<IndexedObjectRow, unknown>[]>(
    () =>
      section.columns.map((colKey) => ({
        id: colKey,
        header: formatRecordFieldLabel(colKey),
        meta: { cellClassName: 'whitespace-nowrap' },
        cell: ({ row }) => {
          const val = row.original.raw[colKey];
          if (val === null || val === undefined) {
            return <span className="text-xs text-muted-foreground">—</span>;
          }
          if (typeof val === 'number') {
            return (
              <span className="font-mono text-xs tabular-nums text-foreground">
                {val.toLocaleString(undefined, { maximumFractionDigits: 4 })}
              </span>
            );
          }
          if (typeof val === 'boolean') {
            return (
              <StatusBadge
                label={val ? 'TRUE' : 'FALSE'}
                tone={val ? StatusTone.HEALTHY : StatusTone.NEUTRAL}
              />
            );
          }
          if (typeof val === 'object') {
            const serialized = JSON.stringify(val);
            return (
              <span
                className="block max-w-[220px] truncate font-mono text-[11px] text-muted-foreground"
                title={serialized}
              >
                {serialized}
              </span>
            );
          }
          return <span className="text-xs text-foreground">{String(val)}</span>;
        },
      })),
    [section.columns],
  );

  return (
    <FormSection
      title={section.label}
      actions={
        <Badge variant="secondary" className="font-mono text-[11px]">
          {section.rows.length} {section.rows.length === 1 ? 'item' : 'items'}
        </Badge>
      }
    >
      <DataTable
        variant="grid"
        maxHeight="360px"
        data={indexedRows}
        columns={columns}
        getRowId={(r) => `${section.path}-${r.__rowIndex}`}
        ariaLabel={`${section.label} items`}
        emptyTitle={`No ${section.label.toLowerCase()}.`}
        pageSize={25}
      />
    </FormSection>
  );
}

function NestedObjectFormSection({
  section,
}: {
  readonly section: NestedObjectSection;
}): React.JSX.Element {
  const items = useMemo(() => buildFieldGridItems(section.data), [section.data]);

  return (
    <>
      {items.length > 0 ? (
        <FormSection title={section.label}>
          <ReadOnlyFieldGrid items={items} />
        </FormSection>
      ) : null}
      {section.data.nestedObjects.map((child) => (
        <NestedObjectFormSection key={child.path} section={child} />
      ))}
      {section.data.objectArrays.map((arr) => (
        <ChildItemsFormSection key={arr.path} section={arr} />
      ))}
    </>
  );
}

export function RecordDetailsPanel({
  record,
  entityDisplayName,
  fields = [],
  primaryKey = [],
  normalizationRejections = [],
}: RecordDetailsPanelProps): React.JSX.Element {
  const partitioned = useMemo(
    () => partitionRecordAttributes(record, fields, primaryKey, normalizationRejections),
    [record, fields, primaryKey, normalizationRejections],
  );
  const topLevelItems = useMemo(() => buildFieldGridItems(partitioned), [partitioned]);

  return (
    <div className="space-y-6">
      <FormSection title={entityDisplayName}>
        {topLevelItems.length > 0 ? (
          <ReadOnlyFieldGrid items={topLevelItems} />
        ) : (
          <p className="text-sm text-muted-foreground">No fields recorded on this record.</p>
        )}
      </FormSection>

      {partitioned.nestedObjects.map((section) => (
        <NestedObjectFormSection key={section.path} section={section} />
      ))}

      {partitioned.objectArrays.map((section) => (
        <ChildItemsFormSection key={section.path} section={section} />
      ))}
    </div>
  );
}
