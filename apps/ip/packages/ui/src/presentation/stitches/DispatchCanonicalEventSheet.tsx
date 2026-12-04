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
import { useDispatchStitchEventMutation } from '../../application/use-stitch-queries';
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
  canonicalEventType: z.string().trim().min(1, 'Canonical event type is required.'),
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
  readonly defaultCanonicalEventType?: string;
}

export function DispatchCanonicalEventSheet({
  open,
  onOpenChange,
  onOpenRun,
  defaultCanonicalEventType,
}: DispatchCanonicalEventSheetProps): React.JSX.Element {
  const [result, setResult] = useState<TriggerStitchEventResult | null>(null);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [wasOpen, setWasOpen] = useState(open);
  const dispatchMutation = useDispatchStitchEventMutation();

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
      canonicalEventType: defaultCanonicalEventType || 'canonical.record.v1',
      correlationId: 'corr_1001',
      payloadText: DEFAULT_EVENT_PAYLOAD,
    },
  });

  useEffect(() => {
    if (open) {
      form.reset({
        canonicalEventType: defaultCanonicalEventType || 'canonical.record.v1',
        correlationId: 'corr_1001',
        payloadText: DEFAULT_EVENT_PAYLOAD,
      });
    }
  }, [open, defaultCanonicalEventType, form]);

  const onSubmit = form.handleSubmit(async (values) => {
    const parsed = parseJsonObject(values.payloadText);
    if (!parsed.ok) {
      return;
    }
    setProblem(null);
    const res = await dispatchMutation.mutateAsync({
      canonicalEventType: values.canonicalEventType,
      correlationId: values.correlationId?.trim() || null,
      payload: parsed.value,
    });
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    setResult(res.value);
    toast.success(`Dispatched canonical event (${res.value.startedRunIds.length} run(s) started).`);
  });

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-xl">
        <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
          <SheetTitle>Test Canonical Event Dispatcher</SheetTitle>
          <SheetDescription>
            Emit a synthetic L3 canonical event to verify Stitch fan-out, idempotency deduplication,
            or WAIT_FOR_EVENT gate signalling.
          </SheetDescription>
        </SheetHeader>

        <Form {...form}>
          <form onSubmit={(e) => void onSubmit(e)} className="flex flex-1 flex-col overflow-hidden">
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              <ApiProblemBanner problem={problem} />

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="canonicalEventType"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel className="text-xs">Canonical Event Type</FormLabel>
                      <FormControl>
                        <Input
                          {...field}
                          placeholder="e.g. canonical.record.created"
                          className="font-mono text-xs"
                        />
                      </FormControl>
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
                      <FormLabel className="text-xs">Canonical JSON Payload</FormLabel>
                      <span className="text-xs text-muted-foreground">Monaco Editor</span>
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
                <div className="rounded-md border border-border bg-muted/40 p-3 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-foreground">Dispatch Outcome</span>
                    <span className="font-mono text-muted-foreground">
                      Deduplicated: {result.deduplicatedRunIds.length}
                    </span>
                  </div>

                  {result.startedRunIds.length > 0 ? (
                    <div className="space-y-1">
                      <span className="text-muted-foreground block">Started Workflow Runs:</span>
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
                      <span className="text-muted-foreground block">Signalled Step Gates:</span>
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
                    <p className="text-muted-foreground italic">
                      No active trigger stitches or gate conditions matched this canonical event.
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
                {dispatchMutation.isPending ? 'Dispatching...' : 'Dispatch Canonical Event'}
              </Button>
            </SheetFooter>
          </form>
        </Form>
      </SheetContent>
    </Sheet>
  );
}
