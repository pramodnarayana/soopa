import { Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@soopa/ui';
import { flexRender, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { Search } from 'lucide-react';
import React, { useCallback, useMemo, useState } from 'react';
import type { NormalizedRecord, OutboundRecord } from '../../domain/trace';
import { RecordDetail } from './RecordDetail';
import { buildRecordsTableColumns } from './records-table-columns';

export interface RecordsTableProps {
  readonly records: readonly NormalizedRecord[];
  readonly entityName: string;
  readonly isLoading?: boolean;
  readonly onSelectRecord?: (record: NormalizedRecord) => void;
  readonly onOpenTraceStitches?: (traceId: string) => void;
  readonly outboundRecords?: readonly OutboundRecord[];
}

function getSingularName(name: string): string {
  if (name.endsWith('ies')) return `${name.slice(0, -3)}y`;
  if (name.endsWith('s') && !name.endsWith('ss')) return name.slice(0, -1);
  return name;
}

export function RecordsTable({
  records,
  entityName,
  isLoading = false,
  onSelectRecord,
  onOpenTraceStitches,
  outboundRecords = [],
}: RecordsTableProps) {
  const [search, setSearch] = useState('');
  const [expandedRowIds, setExpandedRowIds] = useState<Set<string>>(new Set());

  const singularName = useMemo(() => getSingularName(entityName), [entityName]);

  const handleToggleRow = useCallback(
    (rowId: string, record: NormalizedRecord) => {
      setExpandedRowIds((prev) => {
        const next = new Set(prev);
        if (next.has(rowId)) {
          next.delete(rowId);
        } else {
          next.add(rowId);
        }
        return next;
      });
      onSelectRecord?.(record);
    },
    [onSelectRecord],
  );

  const outboundByTrace = useMemo(() => {
    const map = new Map<string, OutboundRecord[]>();
    for (const out of outboundRecords) {
      if (out.traceId) {
        const list = map.get(out.traceId) ?? [];
        list.push(out);
        map.set(out.traceId, list);
      }
      if (out.correlationId) {
        const list = map.get(out.correlationId) ?? [];
        list.push(out);
        map.set(out.correlationId, list);
      }
    }
    return map;
  }, [outboundRecords]);

  const getOutboundsForRecord = useCallback(
    (rec: NormalizedRecord): readonly OutboundRecord[] =>
      outboundByTrace.get(rec.traceId) || outboundByTrace.get(rec.sourceId) || [],
    [outboundByTrace],
  );

  const filteredRecords = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return [...records];

    return records.filter((rec) => {
      if (rec.sourceId.toLowerCase().includes(query)) return true;
      if (rec.id.toLowerCase().includes(query)) return true;

      const dataObj = rec.canonicalData;
      if (dataObj && typeof dataObj === 'object') {
        for (const val of Object.values(dataObj)) {
          if (val !== null && val !== undefined) {
            if (String(val).toLowerCase().includes(query)) return true;
          }
        }
      }
      return false;
    });
  }, [records, search]);

  const columns = useMemo(
    () =>
      buildRecordsTableColumns({
        records,
        entityName,
        expandedRowIds,
        getOutboundsForRecord,
        onToggleRow: handleToggleRow,
      }),
    [records, entityName, expandedRowIds, getOutboundsForRecord, handleToggleRow],
  );

  const table = useReactTable({
    data: filteredRecords,
    columns,
    getRowId: (row) => row.id,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-4">
        <div className="relative w-80">
          <Search
            aria-hidden="true"
            className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground"
          />
          <Input
            aria-label={`Search ${entityName.toLowerCase()}`}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={`Search ${entityName.toLowerCase()}...`}
            className="pl-9 text-xs h-9 bg-card"
          />
        </div>
        <div className="text-xs text-muted-foreground">
          Showing <strong>{filteredRecords.length}</strong> {entityName.toLowerCase()}
        </div>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-label={`${entityName} table`}
        className="table-wrapper rounded-xl border border-border bg-card shadow-sm"
      >
        <Table>
          <TableHeader className="sticky top-0 bg-muted/90 backdrop-blur-sm z-10 border-b border-border">
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id} className="hover:bg-transparent border-0">
                {headerGroup.headers.map((header) => (
                  <TableHead
                    key={header.id}
                    className="font-semibold text-foreground text-xs py-3 px-4"
                  >
                    {header.isPlaceholder
                      ? null
                      : flexRender(header.column.columnDef.header, header.getContext())}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {isLoading ? (
              <TableRow>
                <TableCell
                  colSpan={columns.length}
                  className="h-36 text-center text-xs text-muted-foreground"
                >
                  Loading {entityName.toLowerCase()}...
                </TableCell>
              </TableRow>
            ) : filteredRecords.length === 0 ? (
              <TableRow>
                <TableCell
                  colSpan={columns.length}
                  className="h-36 text-center text-xs text-muted-foreground"
                >
                  No {entityName.toLowerCase()} found. Data synchronization will populate this
                  table.
                </TableCell>
              </TableRow>
            ) : (
              table.getRowModel().rows.map((row) => {
                const isExpanded = expandedRowIds.has(row.id);
                const outs = getOutboundsForRecord(row.original);

                return (
                  <React.Fragment key={row.id}>
                    <TableRow
                      tabIndex={0}
                      onClick={() => handleToggleRow(row.id, row.original)}
                      onKeyDown={(event) => {
                        if (
                          event.target === event.currentTarget &&
                          (event.key === 'Enter' || event.key === ' ')
                        ) {
                          event.preventDefault();
                          handleToggleRow(row.id, row.original);
                        }
                      }}
                      className={`cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring ${
                        isExpanded ? 'bg-muted/30' : 'hover:bg-muted/40'
                      }`}
                    >
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id} className="py-2.5 px-4 align-middle">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </TableCell>
                      ))}
                    </TableRow>

                    {isExpanded ? (
                      <TableRow className="bg-muted/15 border-b border-border hover:bg-muted/15">
                        <TableCell colSpan={columns.length} className="p-4 sm:p-5">
                          <RecordDetail
                            key={row.original.id}
                            record={row.original}
                            entityName={singularName}
                            fallbackOutbound={outs[0]}
                            fallbackOutbounds={outs}
                            onOpenTraceStitches={onOpenTraceStitches}
                          />
                        </TableCell>
                      </TableRow>
                    ) : null}
                  </React.Fragment>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
