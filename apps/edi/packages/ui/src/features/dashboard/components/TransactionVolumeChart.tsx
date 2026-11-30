import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@soopa/ui/components/ui/card';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '@soopa/ui/components/ui/segmented-control';
import { BarChart3 } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { DashboardBucketGranularity, VolumeSeriesBucket } from '../types';
import {
  computeNiceChartMax,
  formatBucketAxisLabel,
  formatBucketTooltipHeading,
  formatInteger,
  resolveAxisLabelStep,
} from '../utils/dashboardFormatters';

type ChartViewMode = 'health' | 'direction';

const CHART_MODE_OPTIONS: readonly SegmentedControlOption<ChartViewMode>[] = [
  { value: 'health', label: 'Health' },
  { value: 'direction', label: 'Direction' },
];

export interface TransactionVolumeChartProps {
  readonly buckets: readonly VolumeSeriesBucket[];
  readonly granularity: DashboardBucketGranularity;
  readonly windowLabel: string;
}

export function TransactionVolumeChart({
  buckets,
  granularity,
  windowLabel,
}: TransactionVolumeChartProps) {
  const [mode, setMode] = useState<ChartViewMode>('health');
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  const { totalInWindow, maxBucketTotal, niceMax, yTicks, axisStep } = useMemo(() => {
    let total = 0;
    let peak = 0;
    for (const bucket of buckets) {
      total += bucket.total;
      if (bucket.total > peak) peak = bucket.total;
    }
    const maxScale = computeNiceChartMax(peak);
    const ticks = [
      maxScale,
      Math.round(maxScale * 0.75),
      Math.round(maxScale * 0.5),
      Math.round(maxScale * 0.25),
      0,
    ];
    return {
      totalInWindow: total,
      maxBucketTotal: peak,
      niceMax: maxScale,
      yTicks: ticks,
      axisStep: resolveAxisLabelStep(buckets.length, granularity),
    };
  }, [buckets, granularity]);

  const activeBucket = activeIndex !== null ? (buckets[activeIndex] ?? null) : null;

  return (
    <Card className="flex h-full flex-col">
      <CardHeader className="flex flex-col gap-3 pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <CardTitle className="text-base font-semibold tracking-tight">
            Transaction Volume
          </CardTitle>
          <CardDescription className="text-xs">
            {granularity === 'hour' ? 'Hourly' : 'Daily'} UTC throughput across{' '}
            {windowLabel.toLowerCase()}
            {maxBucketTotal > 0 ? ` · Peak ${formatInteger(maxBucketTotal)}/${granularity}` : ''}
          </CardDescription>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Legend */}
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            {mode === 'health' ? (
              <>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-emerald-500/85" />
                  Delivered
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-amber-500/85" />
                  In Progress
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-destructive" />
                  Failed
                </span>
              </>
            ) : (
              <>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-sky-500/85" />
                  Inbound
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-xs bg-indigo-500/85" />
                  Outbound
                </span>
              </>
            )}
          </div>

          {/* Mode Toggle */}
          <SegmentedControl
            value={mode}
            onChange={setMode}
            options={CHART_MODE_OPTIONS}
            ariaLabel="Chart breakdown mode"
          />
        </div>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col justify-between gap-3 pt-1">
        {totalInWindow === 0 ? (
          <div className="flex min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-border bg-muted/20 px-4 py-8 text-center">
            <div className="mb-2.5 flex h-10 w-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
              <BarChart3 aria-hidden="true" className="h-5 w-5" />
            </div>
            <p className="text-sm font-medium text-foreground">
              No EDI transactions in this window
            </p>
            <p className="mt-1 max-w-sm text-xs text-muted-foreground">
              Traffic volume will plot here automatically as inbound and outbound interchanges are
              processed.
            </p>
          </div>
        ) : (
          <>
            {/* Interactive Inspection Header */}
            <div className="flex min-h-8 flex-wrap items-center justify-between gap-2 rounded-md border border-border/60 bg-muted/25 px-3 py-1.5 text-xs">
              {activeBucket ? (
                <>
                  <span className="font-medium text-foreground">
                    {formatBucketTooltipHeading(activeBucket.bucket_start, granularity)}
                  </span>
                  <div className="flex flex-wrap items-center gap-3 tabular-nums">
                    <span className="font-semibold text-foreground">
                      {formatInteger(activeBucket.total)} total
                    </span>
                    <span className="text-emerald-600 dark:text-emerald-400">
                      {formatInteger(activeBucket.delivered)} delivered
                    </span>
                    {activeBucket.in_progress > 0 ? (
                      <span className="text-amber-600 dark:text-amber-400">
                        {formatInteger(activeBucket.in_progress)} in progress
                      </span>
                    ) : null}
                    {activeBucket.failed > 0 ? (
                      <span className="font-medium text-destructive">
                        {formatInteger(activeBucket.failed)} failed
                      </span>
                    ) : null}
                    <span className="text-muted-foreground">
                      ({formatInteger(activeBucket.inbound)} in ·{' '}
                      {formatInteger(activeBucket.outbound)} out)
                    </span>
                  </div>
                </>
              ) : (
                <>
                  <span className="text-muted-foreground">
                    Hover or focus any time bucket to inspect exact delivery and direction counts
                  </span>
                  <span className="font-medium text-foreground tabular-nums">
                    {formatInteger(totalInWindow)} total transactions
                  </span>
                </>
              )}
            </div>

            {/* Chart Plot Area */}
            <div className="flex gap-2.5 pt-1">
              {/* Y-Axis Labels */}
              <div
                className="flex h-48 w-9 shrink-0 flex-col justify-between pb-0.5 text-right font-mono text-[11px] text-muted-foreground tabular-nums"
                aria-hidden="true"
              >
                {yTicks.map((tick, idx) => (
                  <span key={`${tick}-${idx}`} className="leading-none">
                    {formatInteger(tick)}
                  </span>
                ))}
              </div>

              {/* Plot Grid + Stacked Bars */}
              <div className="min-w-0 flex-1">
                <div className="relative h-48">
                  {/* Horizontal Gridlines */}
                  <div
                    className="pointer-events-none absolute inset-0 flex flex-col justify-between"
                    aria-hidden="true"
                  >
                    {yTicks.map((tick, idx) => (
                      <div
                        key={`grid-${tick}-${idx}`}
                        className={
                          idx === yTicks.length - 1
                            ? 'border-b border-border'
                            : 'border-b border-dashed border-border/60'
                        }
                      />
                    ))}
                  </div>

                  {/* Interactive Columns */}
                  <div
                    className="relative z-10 flex h-full items-end gap-1 px-0.5"
                    onMouseLeave={() => setActiveIndex(null)}
                  >
                    {buckets.map((bucket, idx) => {
                      const isActive = activeIndex === idx;
                      const heightPct = niceMax > 0 ? (bucket.total / niceMax) * 100 : 0;
                      const segments =
                        mode === 'health'
                          ? [
                              {
                                key: 'failed',
                                count: bucket.failed,
                                className: 'bg-destructive',
                              },
                              {
                                key: 'in_progress',
                                count: bucket.in_progress,
                                className: 'bg-amber-500/85',
                              },
                              {
                                key: 'delivered',
                                count: bucket.delivered,
                                className: 'bg-emerald-500/85',
                              },
                            ]
                          : [
                              {
                                key: 'outbound',
                                count: bucket.outbound,
                                className: 'bg-indigo-500/85',
                              },
                              {
                                key: 'inbound',
                                count: bucket.inbound,
                                className: 'bg-sky-500/85',
                              },
                            ];

                      const ariaLabel = `${formatBucketTooltipHeading(bucket.bucket_start, granularity)}: ${bucket.total} total, ${bucket.delivered} delivered, ${bucket.failed} failed, ${bucket.in_progress} in progress`;

                      return (
                        <button
                          key={bucket.bucket_start}
                          type="button"
                          aria-label={ariaLabel}
                          onMouseEnter={() => setActiveIndex(idx)}
                          onFocus={() => setActiveIndex(idx)}
                          onBlur={() => setActiveIndex((prev) => (prev === idx ? null : prev))}
                          className={`group relative flex h-full flex-1 flex-col justify-end rounded-t-xs transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring ${
                            isActive ? 'bg-accent/60' : 'hover:bg-accent/40'
                          }`}
                        >
                          {bucket.total > 0 ? (
                            <div
                              className="mx-auto flex w-full max-w-7 flex-col overflow-hidden rounded-t-xs transition-all"
                              style={{ height: `${Math.max(heightPct, 3)}%` }}
                            >
                              {segments.map((seg) => {
                                if (seg.count <= 0) return null;
                                const segPct = (seg.count / bucket.total) * 100;
                                return (
                                  <span
                                    key={seg.key}
                                    className={`block w-full ${seg.className}`}
                                    style={{ height: `${segPct}%` }}
                                  />
                                );
                              })}
                            </div>
                          ) : (
                            <span className="mx-auto block h-0.5 w-full max-w-7 rounded-full bg-border/40" />
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* X-Axis Labels */}
                <div
                  className="mt-2 flex items-center gap-1 px-0.5 font-mono text-[10px] text-muted-foreground tabular-nums"
                  aria-hidden="true"
                >
                  {buckets.map((bucket, idx) => {
                    const showLabel = idx % axisStep === 0 || idx === buckets.length - 1;
                    return (
                      <div
                        key={`axis-${bucket.bucket_start}`}
                        className="flex-1 truncate text-center"
                      >
                        {showLabel ? formatBucketAxisLabel(bucket.bucket_start, granularity) : ''}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
