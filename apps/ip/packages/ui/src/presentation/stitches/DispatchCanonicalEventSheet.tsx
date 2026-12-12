import { zodResolver } from '@hookform/resolvers/zod';
import {
  type ApiProblem,
  Button,
  CopyableIdPill,
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  Input,
  MonacoCodeEditor,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui';
import React, { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import {
  useDispatchStitchEventMutation,
  useStitchesQuery,
} from '../../application/use-stitch-queries';
import { parseJsonObject } from '../../domain/replay/parse-json-object';
import type { TriggerStitchEventResult } from '../../domain/stitch';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';

const DEFAULT_EVENT_PAYLOAD = JSON.stringify(
  {
    source_id: 'rec_1001',
    status: 'ACTIVE',
  },
  null,
  2,
);

const dispatchEventSchema = z.object({
  stitchId: z.string().trim().min(1, 'Select a target Stitch.'),
  correlationId: z.string().trim().optional(),
  payloadText: z.string().superRefine((val, ctx) => {
    const parsed = parseJsonObject(val);
    if (!parsed.ok) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: `Invalid JSON: ${parsed.reason}`,
      });
    }
  }),
});

type DispatchEventFormValues = z.infer<typeof dispatchEventSchema>;

export interface DispatchCanonicalEventSheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly onOpenRun: (runId: string) => void;
  readonly defaultStitchId?: string;
}

export function DispatchCanonicalEventSheet({
  open,
  onOpenChange,
  onOpenRun,
  defaultStitchId,
}: DispatchCanonicalEventSheetProps): React.JSX.Element {
  const [result, setResult] = useState<TriggerStitchEventResult | null>(null);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [wasOpen, setWasOpen] = useState(open);
  const stitchesView = useStitchesQuery(open);
  const dispatchMutation = useDispatchStitchEventMutation();

  const stitches = stitchesView.data ?? [];
  const fallbackStitchId = defaultStitchId || stitches[0]?.id || '';

  if (open && !wasOpen) {
    setWasOpen(true);
    setResult(null);
    setProblem(null);
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  const form = useForm<DispatchEventFormValues>({
    resolver: zodResolver(dispatchEventSchema),
    mode: 'onChange',
    defaultValues: {
      stitchId: fallbackStitchId,
      correlationId: 'corr_1001',
      payloadText: DEFAULT_EVENT_PAYLOAD,
    },
  });

  useEffect(() => {
    if (open) {
      form.reset({
        stitchId: fallbackStitchId,
        correlationId: 'corr_1001',
        payloadText: DEFAULT_EVENT_PAYLOAD,
      });
    }
  }, [open, fallbackStitchId, form]);

  const onSubmit = form.handleSubmit(async (values) => {
    const parsed = parseJsonObject(values.payloadText);
    if (!parsed.ok) {
      return;
    }
    setProblem(null);
    const res = await dispatchMutation.mutateAsync({
      stitchId: values.stitchId,
      correlationId: values.correlationId?.trim() || null,
      payload: parsed.value,
    });
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    setResult(res.value);
    toast.success(`Dispatched test event (${res.value.startedRunIds.length} run(s) started).`);
  });

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl">
        <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
          <SheetTitle>Test Stitch Dispatch</SheetTitle>
          <SheetDescription>
            Send a synthetic test payload directly to a Stitch to verify routing, mapping, and
            execution behavior.
          </SheetDescription>
        </SheetHeader>

        <Form {...form}>
          <form onSubmit={(e) => void onSubmit(e)} className="flex flex-1 flex-col overflow-hidden">
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              <ApiProblemBanner problem={problem ?? stitchesView.problem} />

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="stitchId"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel className="text-xs">Target Stitch</FormLabel>
                      <Select value={field.value} onValueChange={field.onChange}>
                        <FormControl>
                          <SelectTrigger aria-label="Select target Stitch" className="text-xs">
                            <SelectValue placeholder="Choose a Stitch" />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {stitches.map((stitch) => (
                            <SelectItem key={stitch.id} value={stitch.id}>
                              {stitch.name || stitch.id} ({stitch.status})
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="correlationId"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel className="text-xs">Correlation ID (Optional)</FormLabel>
                      <FormControl>
                        <Input {...field} placeholder="corr_..." className="font-mono text-xs" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              <FormField
                control={form.control}
                name="payloadText"
                render={({ field }) => (
                  <FormItem>
                    <div className="flex items-center justify-between">
                      <FormLabel className="text-xs">Test JSON Payload</FormLabel>
                      <span className="text-xs text-muted-foreground">JSON</span>
                    </div>
                    <FormControl>
                      <MonacoCodeEditor
                        height={220}
                        language="json"
                        value={field.value}
                        onChange={field.onChange}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              {result ? (
                <div className="space-y-2 rounded-md border border-border bg-muted/40 p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-foreground">Dispatch Outcome</span>
                    <span className="font-mono text-muted-foreground">
                      Deduplicated: {result.deduplicatedRunIds.length}
                    </span>
                  </div>

                  {result.startedRunIds.length > 0 ? (
                    <div className="space-y-1">
                      <span className="block text-muted-foreground">Started Runs:</span>
                      <div className="flex flex-wrap gap-1.5">
                        {result.startedRunIds.map((runId) => (
                          <div
                            key={runId}
                            className="inline-flex items-center gap-1.5 rounded border border-border bg-background px-2 py-1"
                          >
                            <CopyableIdPill value={runId} />
                            <Button
                              type="button"
                              variant="link"
                              size="xs"
                              onClick={() => {
                                onOpenChange(false);
                                onOpenRun(runId);
                              }}
                              className="h-auto p-0 text-[11px]"
                            >
                              Open Run
                            </Button>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {result.signalledStepIds.length > 0 ? (
                    <div className="space-y-1">
                      <span className="block text-muted-foreground">Signalled Gates:</span>
                      <div className="flex flex-wrap gap-1">
                        {result.signalledStepIds.map((stepId) => (
                          <code
                            key={stepId}
                            className="rounded bg-background px-1.5 py-0.5 font-mono"
                          >
                            {stepId}
                          </code>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {result.startedRunIds.length === 0 && result.signalledStepIds.length === 0 ? (
                    <p className="italic text-muted-foreground">
                      No active runs were triggered for this payload.
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>

            <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={dispatchMutation.isPending}
                onClick={() => onOpenChange(false)}
              >
                Close
              </Button>
              <Button
                type="submit"
                size="sm"
                disabled={dispatchMutation.isPending || !form.formState.isValid}
              >
                {dispatchMutation.isPending ? 'Dispatching...' : 'Dispatch Test Event'}
              </Button>
            </SheetFooter>
          </form>
        </Form>
      </SheetContent>
    </Sheet>
  );
}
