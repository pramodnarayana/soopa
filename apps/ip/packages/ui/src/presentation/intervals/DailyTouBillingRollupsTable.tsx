import { zodResolver } from '@hookform/resolvers/zod';
import {
  type ApiProblem,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CopyableIdPill,
  DataTable,
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  Input,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui';
import { type ColumnDef, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { BarChart3, Check, Receipt, Search } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import type { DailyTouRollup } from '../../domain/intervals';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';

const settlementReceiptSchema = z.object({
  receiptId: z.string().trim().min(1, 'Settlement receipt ID is required.'),
});

type SettlementReceiptFormValues = z.infer<typeof settlementReceiptSchema>;

export interface DailyTouBillingRollupsTableProps {
  readonly rollups: readonly DailyTouRollup[];
  readonly isLoading?: boolean;
  readonly selectedFeederId: string | null;
  readonly searchDeviceId: string;
  readonly onSearchDeviceIdChange: (value: string) => void;
  readonly onInspectDeviceCurve: (sourceDeviceId: string) => void;
  readonly onRecordSettlementReceipt?: (batchId: string, receiptId: string) => Promise<boolean>;
  readonly isRecordingReceipt?: boolean;
  readonly receiptProblem?: ApiProblem | null;
  readonly onClearReceiptProblem?: () => void;
}

export function DailyTouBillingRollupsTable({
  rollups,
  isLoading = false,
  selectedFeederId,
  searchDeviceId,
  onSearchDeviceIdChange,
  onInspectDeviceCurve,
  onRecordSettlementReceipt,
  isRecordingReceipt = false,
  receiptProblem = null,
  onClearReceiptProblem,
}: DailyTouBillingRollupsTableProps) {
  const [receiptSheetBatchId, setReceiptSheetBatchId] = useState<string | null>(null);
  const receiptForm = useForm<SettlementReceiptFormValues>({
    resolver: zodResolver(settlementReceiptSchema),
    mode: 'onChange',
    defaultValues: { receiptId: '' },
  });

  const filteredData = useMemo(() => {
    const query = searchDeviceId.trim().toLowerCase();
    return rollups.filter((r) => {
      if (selectedFeederId && r.feederId !== selectedFeederId) {
        return false;
      }
      if (query) {
        return (
          r.sourceDeviceId.toLowerCase().includes(query) ||
          r.gemDeviceId.toLowerCase().includes(query)
        );
      }
      return true;
    });
  }, [rollups, selectedFeederId, searchDeviceId]);

  const columns = useMemo<ColumnDef<DailyTouRollup>[]>(
    () => [
      {
        accessorKey: 'sourceDeviceId',
        header: 'Device ID',
        cell: ({ row }) => (
          <div className="flex flex-col gap-0.5">
            <span className="font-mono text-xs font-semibold text-foreground">
              {row.original.sourceDeviceId}
            </span>
            <span className="font-mono text-[11px] text-muted-foreground">
              GEM: {row.original.gemDeviceId}
            </span>
          </div>
        ),
      },
      {
        accessorKey: 'feederId',
        header: 'Feeder',
        cell: ({ row }) => (
          <Badge variant="outline" className="font-mono">
            {row.original.feederId}
          </Badge>
        ),
      },
      {
        accessorKey: 'peakVolume',
        header: 'Peak Volume',
        cell: ({ row }) => (
          <span className="font-mono text-xs font-medium tabular-nums">
            {row.original.peakVolume}
          </span>
        ),
      },
      {
        accessorKey: 'shoulderVolume',
        header: 'Shoulder Volume',
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums">{row.original.shoulderVolume}</span>
        ),
      },
      {
        accessorKey: 'offPeakVolume',
        header: 'Off-Peak Volume',
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums">{row.original.offPeakVolume}</span>
        ),
      },
      {
        accessorKey: 'netExportVolume',
        header: 'Net Export',
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums">{row.original.netExportVolume}</span>
        ),
      },
      {
        accessorKey: 'maxDemandKw',
        header: 'Max Demand (kW)',
        cell: ({ row }) => (
          <span className="font-mono text-xs font-semibold tabular-nums">
            {row.original.maxDemandKw}
          </span>
        ),
      },
      {
        id: 'intervalHealth',
        header: 'Interval Health',
        cell: ({ row }) => {
          const valid = row.original.validIntervals;
          const quar = row.original.quarantinedIntervals;
          return (
            <div className="flex items-center gap-1.5 tabular-nums">
              <Badge variant={valid >= 96 && quar === 0 ? 'success' : 'secondary'}>
                {valid} / 96 valid
              </Badge>
              {quar > 0 ? <Badge variant="destructive">{quar} quarantined</Badge> : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'deliveryReceiptId',
        header: 'Settlement Receipt',
        cell: ({ row }) => {
          const receipt = row.original.deliveryReceiptId;
          if (receipt) {
            return <CopyableIdPill value={receipt} truncateLength={16} />;
          }
          if (!onRecordSettlementReceipt) {
            return <span className="text-xs text-muted-foreground">Unsettled</span>;
          }
          return (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={(e) => {
                e.stopPropagation();
                onClearReceiptProblem?.();
                setReceiptSheetBatchId(row.original.latestBatchId);
                receiptForm.reset({
                  receiptId: `rcpt_${row.original.serviceDate.replaceAll('-', '')}_01`,
                });
              }}
            >
              <Receipt className="h-3 w-3" />
              <span>Record Receipt</span>
            </Button>
          );
        },
      },
      {
        id: 'actions',
        header: 'Actions',
        cell: ({ row }) => (
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={(e) => {
              e.stopPropagation();
              onInspectDeviceCurve(row.original.sourceDeviceId);
            }}
          >
            <BarChart3 className="h-3 w-3" />
            <span>Inspect 96-Slot Curve</span>
          </Button>
        ),
      },
    ],
    [onInspectDeviceCurve, onRecordSettlementReceipt, onClearReceiptProblem, receiptForm],
  );

  const table = useReactTable({
    data: filteredData,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  const receiptIdValue = receiptForm.watch('receiptId');
  const handleConfirmReceipt = receiptForm.handleSubmit(async (values) => {
    if (!receiptSheetBatchId || !onRecordSettlementReceipt) {
      return;
    }
    const result = await onRecordSettlementReceipt(receiptSheetBatchId, values.receiptId);
    if (result === true) {
      setReceiptSheetBatchId(null);
    }
  });

  return (
    <>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 space-y-0">
          <div>
            <CardTitle className="flex items-center gap-2">
              <span>Time-of-Use Rollups</span>
              {selectedFeederId ? (
                <Badge variant="secondary">Feeder: {selectedFeederId}</Badge>
              ) : null}
            </CardTitle>
          </div>
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              value={searchDeviceId}
              onChange={(e) => onSearchDeviceIdChange(e.target.value)}
              aria-label="Filter rollups by device ID"
              placeholder="Search device ID or GEM ID..."
              className="pl-8"
            />
          </div>
        </CardHeader>

        <CardContent>
          <DataTable
            table={table}
            columnsLength={columns.length}
            isLoading={isLoading}
            dataLength={filteredData.length}
            ariaLabel="Daily Time-of-Use settlement rollups"
            emptyIcon={<BarChart3 className="h-5 w-5" />}
            emptyTitle="No TOU Settlement Rollups Found"
            emptyDescription="Process an interval batch for the selected service date to compute TOU settlement rollups."
            onRowClick={(row) => onInspectDeviceCurve(row.original.sourceDeviceId)}
          />
        </CardContent>
      </Card>

      <Sheet
        open={Boolean(receiptSheetBatchId)}
        onOpenChange={(open) => {
          if (!open) {
            onClearReceiptProblem?.();
            setReceiptSheetBatchId(null);
          }
        }}
      >
        <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-md">
          <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
            <SheetTitle>Record Downstream Settlement Receipt</SheetTitle>
            <SheetDescription>
              Attach the downstream billing or settlement acknowledgement receipt ID to macro-batch{' '}
              <code className="font-mono text-xs text-foreground">{receiptSheetBatchId}</code>.
            </SheetDescription>
          </SheetHeader>
          <Form {...receiptForm}>
            <form
              onSubmit={(e) => void handleConfirmReceipt(e)}
              className="flex flex-1 flex-col overflow-hidden"
            >
              <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
                <ApiProblemBanner problem={receiptProblem} />
                <FormField
                  control={receiptForm.control}
                  name="receiptId"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel htmlFor="settlement-receipt-input">
                        Settlement Receipt ID *
                      </FormLabel>
                      <FormControl>
                        <Input
                          {...field}
                          id="settlement-receipt-input"
                          placeholder="e.g. SETTLE-RCPT-20261029-01"
                          className="font-mono"
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
              <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    onClearReceiptProblem?.();
                    setReceiptSheetBatchId(null);
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  size="sm"
                  disabled={!receiptIdValue.trim() || isRecordingReceipt}
                >
                  <Check aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Save Receipt</span>
                </Button>
              </SheetFooter>
            </form>
          </Form>
        </SheetContent>
      </Sheet>
    </>
  );
}
