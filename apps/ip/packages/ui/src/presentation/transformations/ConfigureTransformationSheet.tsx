import { zodResolver } from '@hookform/resolvers/zod';
import {
  type ApiProblem,
  Button,
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  Input,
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
import React, { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { useBindStreamTransformationMutation } from '../../application/use-transformation-queries';
import { TransformationMode, type TransformationModeValue } from '../../domain/enums';
import type {
  BindStreamTransformationInput,
  RegisteredTransformer,
} from '../../domain/transformation';
import { isTransformationModeValue } from '../../domain/type-guards';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';

const configureTransformationSchema = z
  .object({
    stream: z.string().trim().min(1, 'Source stream name is required.'),
    transformationId: z.string().min(1, 'Select a registered code transformer.'),
    version: z
      .string()
      .trim()
      .refine(
        (v) => /^\d+$/.test(v) && Number(v) >= 1,
        'Active version must be a positive integer.',
      ),
    mode: z.enum([
      TransformationMode.ACTIVE,
      TransformationMode.SHADOW,
      TransformationMode.DISABLED,
    ]),
    shadowVer: z.string().trim().optional(),
  })
  .superRefine((values, ctx) => {
    if (
      values.mode === TransformationMode.SHADOW &&
      values.shadowVer &&
      (!/^\d+$/.test(values.shadowVer) || Number(values.shadowVer) < 1)
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['shadowVer'],
        message: 'Shadow version must be a positive integer.',
      });
    }
  });

type ConfigureTransformationValues = z.infer<typeof configureTransformationSchema>;

function buildBindTransformationPayload(
  values: ConfigureTransformationValues,
): BindStreamTransformationInput {
  const parsedShadow = values.shadowVer?.trim() ? Number(values.shadowVer) : null;
  const validShadow =
    values.mode === TransformationMode.SHADOW &&
    parsedShadow !== null &&
    !Number.isNaN(parsedShadow)
      ? parsedShadow
      : null;

  return {
    transformationId: values.transformationId,
    transformationVersion: Number(values.version) || 1,
    mode: values.mode,
    shadowTransformationVersion: validShadow,
  };
}

function toTransformerCompositeKey(tr: RegisteredTransformer): string {
  return `${tr.transformationId}@${tr.transformationVersion}`;
}

export interface ConfigureTransformationSheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly connectionId: string;
  readonly transformers: readonly RegisteredTransformer[];
}

export function ConfigureTransformationSheet({
  open,
  onOpenChange,
  connectionId,
  transformers,
}: ConfigureTransformationSheetProps): React.JSX.Element {
  const defaultId = transformers[0]?.transformationId ?? '';
  const defaultVer = String(transformers[0]?.transformationVersion ?? 1);
  const [submitProblem, setSubmitProblem] = useState<ApiProblem | null>(null);
  const bindMutation = useBindStreamTransformationMutation();

  const form = useForm<ConfigureTransformationValues>({
    resolver: zodResolver(configureTransformationSchema),
    defaultValues: {
      stream: 'events',
      transformationId: defaultId,
      version: defaultVer,
      mode: TransformationMode.ACTIVE,
      shadowVer: '',
    },
  });

  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open && !wasOpenRef.current) {
      wasOpenRef.current = true;
      const firstId = transformers[0]?.transformationId ?? '';
      const firstVer = String(transformers[0]?.transformationVersion ?? 1);
      form.reset({
        stream: 'events',
        transformationId: firstId,
        version: firstVer,
        mode: TransformationMode.ACTIVE,
        shadowVer: '',
      });
      setSubmitProblem(null);
    } else if (!open) {
      wasOpenRef.current = false;
    } else if (open && !form.getValues('transformationId') && transformers[0]) {
      form.setValue('transformationId', transformers[0].transformationId);
      form.setValue('version', String(transformers[0].transformationVersion));
    }
  }, [open, transformers, form]);

  const mode = form.watch('mode');
  const activeVersionWatch = form.watch('version');

  const onSubmit = form.handleSubmit(async (values) => {
    setSubmitProblem(null);
    const res = await bindMutation.mutateAsync({
      connectionId,
      stream: values.stream,
      input: buildBindTransformationPayload(values),
    });
    if (!res.ok) {
      setSubmitProblem(res.error);
      return;
    }
    toast.success(`Configured L3 Transformation for stream "${res.value.stream}".`);
    onOpenChange(false);
  });

  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) setSubmitProblem(null);
        onOpenChange(next);
      }}
    >
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-lg">
        <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
          <SheetTitle>Configure Stream L3 Transformation</SheetTitle>
          <SheetDescription>
            Attach a versioned code Transformer to normalize L2 replica records into canonical L3
            entities.
          </SheetDescription>
        </SheetHeader>

        <Form {...form}>
          <form onSubmit={(e) => void onSubmit(e)} className="flex flex-1 flex-col overflow-hidden">
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              <ApiProblemBanner problem={submitProblem} />

              <FormField
                control={form.control}
                name="stream"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Source Stream Name</FormLabel>
                    <FormControl>
                      <Input {...field} className="font-mono text-sm" />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="transformationId"
                render={({ field }) => {
                  const matchedCurrent =
                    transformers.find(
                      (tr) =>
                        tr.transformationId === field.value &&
                        String(tr.transformationVersion) === activeVersionWatch,
                    ) ?? transformers.find((tr) => tr.transformationId === field.value);
                  const selectValue = matchedCurrent
                    ? toTransformerCompositeKey(matchedCurrent)
                    : '';
                  return (
                    <FormItem>
                      <FormLabel>Registered Code Transformer</FormLabel>
                      <Select
                        value={selectValue}
                        onValueChange={(compositeKey) => {
                          const matched = transformers.find(
                            (tr) => toTransformerCompositeKey(tr) === compositeKey,
                          );
                          if (matched) {
                            field.onChange(matched.transformationId);
                            form.setValue('version', String(matched.transformationVersion));
                          }
                        }}
                      >
                        <FormControl>
                          <SelectTrigger aria-label="Select code transformer">
                            <SelectValue placeholder="Choose transformer" />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {transformers.map((tr) => {
                            const key = toTransformerCompositeKey(tr);
                            return (
                              <SelectItem key={key} value={key}>
                                {tr.transformationId} (v{tr.transformationVersion})
                              </SelectItem>
                            );
                          })}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  );
                }}
              />

              <div className="grid grid-cols-2 gap-3">
                <FormField
                  control={form.control}
                  name="version"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Active Version</FormLabel>
                      <FormControl>
                        <Input {...field} type="number" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />

                <FormField
                  control={form.control}
                  name="mode"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Execution Mode</FormLabel>
                      <Select
                        value={field.value}
                        onValueChange={(v) => {
                          if (isTransformationModeValue(v)) {
                            field.onChange(v as TransformationModeValue);
                          }
                        }}
                      >
                        <FormControl>
                          <SelectTrigger aria-label="Select transformation mode">
                            <SelectValue />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          <SelectItem value={TransformationMode.ACTIVE}>ACTIVE</SelectItem>
                          <SelectItem value={TransformationMode.SHADOW}>
                            SHADOW (Dual Eval)
                          </SelectItem>
                          <SelectItem value={TransformationMode.DISABLED}>DISABLED</SelectItem>
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              {mode === TransformationMode.SHADOW ? (
                <FormField
                  control={form.control}
                  name="shadowVer"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Shadow Candidate Version</FormLabel>
                      <FormControl>
                        <Input {...field} type="number" placeholder="2" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              ) : null}
            </div>

            <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
              <Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={bindMutation.isPending}>
                {bindMutation.isPending ? 'Saving...' : 'Save Transformation'}
              </Button>
            </SheetFooter>
          </form>
        </Form>
      </SheetContent>
    </Sheet>
  );
}
