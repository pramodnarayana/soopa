import { DataTable, FormSection } from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import React, { useMemo } from 'react';
import type { ConnectionEntityField } from '../../domain/connection-entity';

export interface SubscribedEntitySchemaPanelProps {
  readonly primaryKey: readonly string[];
  readonly fields: readonly ConnectionEntityField[];
}

export function SubscribedEntitySchemaPanel({
  primaryKey,
  fields,
}: SubscribedEntitySchemaPanelProps): React.JSX.Element {
  const pkSet = useMemo(() => new Set(primaryKey.map((k) => k.toLowerCase())), [primaryKey]);

  const columns = useMemo<readonly ColumnDef<ConnectionEntityField, unknown>[]>(
    () => [
      {
        accessorKey: 'name',
        header: 'Field',
        cell: ({ row }) => {
          const isPk = pkSet.has(row.original.name.toLowerCase());
          return (
            <div className="flex items-center gap-1.5 font-mono text-xs text-foreground">
              <span>{row.original.name}</span>
              {isPk ? (
                <span className="rounded bg-primary/10 px-1 py-0.5 text-[10px] font-medium text-brand-ink">
                  PK
                </span>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'dataType',
        header: 'Type',
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">{row.original.dataType}</span>
        ),
      },
      {
        accessorKey: 'nullable',
        header: 'Nullable',
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {row.original.nullable ? 'Yes' : 'No'}
          </span>
        ),
      },
    ],
    [pkSet],
  );

  return (
    <FormSection
      title="Schema Fields"
      description="Discovered stream attributes and primary key columns."
      actions={
        primaryKey.length > 0 ? (
          <span className="font-mono text-xs text-muted-foreground">
            Primary Key: {primaryKey.join(', ')}
          </span>
        ) : undefined
      }
    >
      <DataTable
        variant="grid"
        maxHeight="none"
        data={fields}
        columns={columns}
        getRowId={(row) => row.name}
        ariaLabel="Entity schema fields"
        emptyTitle="No schema fields recorded for this entity."
        pageSize={100}
      />
    </FormSection>
  );
}
