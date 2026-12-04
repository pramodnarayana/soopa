import {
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
} from '@soopa/ui';
import { Zap } from 'lucide-react';
import React from 'react';
import type { Control } from 'react-hook-form';
import { PushCadenceMode, type PushCadenceModeValue } from '../../domain/simulator';
import type { SimulatorEntityFormValues } from './simulator-entity-schema';

interface CadenceFieldDescriptor {
  readonly name: Exclude<keyof SimulatorEntityFormValues, 'pushMode'>;
  readonly label: string;
  readonly inputType?: 'number' | 'text';
  readonly step?: string;
  readonly min?: number;
  readonly max?: number;
  readonly placeholder?: string;
  readonly hint?: string;
  readonly mono?: boolean;
}

const PUSH_MODE_OPTIONS: readonly {
  readonly value: PushCadenceModeValue;
  readonly label: string;
}[] = [
  { value: PushCadenceMode.MANUAL, label: 'Manual (On-Demand trigger per click)' },
  {
    value: PushCadenceMode.RANDOM_BURST,
    label: 'Random Burst (Random burst size & variable interval)',
  },
  {
    value: PushCadenceMode.CONSTANT_PACED,
    label: 'Constant Paced (Fixed rate, e.g. 1 message every sec)',
  },
  {
    value: PushCadenceMode.POISSON_JITTER,
    label: 'Poisson Jitter (Stochastic delays & variable batch sizes)',
  },
  {
    value: PushCadenceMode.CRON_BATCH,
    label: 'Scheduled Cron Batch (Periodic bulk emission)',
  },
  {
    value: PushCadenceMode.CHAOS_FAULT,
    label: 'Chaos & Fault Injection (Deliberate packet drops & latency)',
  },
  {
    value: PushCadenceMode.DIURNAL_WAVE,
    label: 'Diurnal Wave (Circadian day/night curve with peak hours)',
  },
  { value: PushCadenceMode.THIN_PUSH, label: 'Thin Push (Lightweight ping notifications)' },
];

const PUSH_MODE_FIELDS: Readonly<
  Record<
    PushCadenceModeValue,
    {
      readonly gridClass: string;
      readonly fields: readonly CadenceFieldDescriptor[];
    }
  >
> = {
  [PushCadenceMode.MANUAL]: {
    gridClass: 'sm:grid-cols-2',
    fields: [
      {
        name: 'manualRecords',
        label: 'Records per Push',
        inputType: 'number',
        min: 1,
        max: 5000,
        hint: 'Number of records emitted when "Simulate Data" is clicked',
      },
    ],
  },
  [PushCadenceMode.RANDOM_BURST]: {
    gridClass: 'sm:grid-cols-3',
    fields: [
      {
        name: 'randomMinBatch',
        label: 'Min Burst Batch',
        inputType: 'number',
        min: 1,
        max: 5000,
        hint: 'e.g. 2 at a time',
      },
      {
        name: 'randomMaxBatch',
        label: 'Max Burst Batch',
        inputType: 'number',
        min: 1,
        max: 5000,
        hint: 'e.g. 6 at a time',
      },
      {
        name: 'randomInterval',
        label: 'Interval (Seconds)',
        inputType: 'number',
        step: 'any',
        min: 0.01,
        hint: 'Seconds between bursts',
      },
    ],
  },
  [PushCadenceMode.CONSTANT_PACED]: {
    gridClass: 'sm:grid-cols-2',
    fields: [
      {
        name: 'constantRate',
        label: 'Messages per Second',
        inputType: 'number',
        step: 'any',
        min: 0.001,
        hint: 'e.g. 1.0 = 1 msg every sec, 0.2 = 1 msg every 5 sec',
      },
    ],
  },
  [PushCadenceMode.POISSON_JITTER]: {
    gridClass: 'sm:grid-cols-4',
    fields: [
      { name: 'poissonMinDelay', label: 'Min Delay (s)', inputType: 'number', step: 'any', min: 0 },
      {
        name: 'poissonMaxDelay',
        label: 'Max Delay (s)',
        inputType: 'number',
        step: 'any',
        min: 0.1,
      },
      { name: 'poissonMinBatch', label: 'Min Batch', inputType: 'number', min: 1 },
      { name: 'poissonMaxBatch', label: 'Max Batch', inputType: 'number', min: 1 },
    ],
  },
  [PushCadenceMode.CRON_BATCH]: {
    gridClass: 'sm:grid-cols-2',
    fields: [
      {
        name: 'cronBatchSize',
        label: 'Batch Size',
        inputType: 'number',
        min: 1,
        hint: 'Records emitted per cron cycle',
      },
      {
        name: 'cronExpression',
        label: 'Cron Expression',
        inputType: 'text',
        placeholder: '*/5 * * * *',
        hint: '5-part cron syntax (e.g. */5 * * * *)',
        mono: true,
      },
    ],
  },
  [PushCadenceMode.CHAOS_FAULT]: {
    gridClass: 'sm:grid-cols-3',
    fields: [
      {
        name: 'chaosDropRate',
        label: 'Drop Rate (%)',
        inputType: 'number',
        step: '1',
        min: 0,
        max: 100,
        hint: 'Percentage of dropped packets',
      },
      {
        name: 'chaosInterval',
        label: 'Base Interval (s)',
        inputType: 'number',
        step: 'any',
        min: 0.01,
      },
      { name: 'chaosBatchSize', label: 'Batch Size', inputType: 'number', min: 1 },
    ],
  },
  [PushCadenceMode.DIURNAL_WAVE]: {
    gridClass: 'sm:grid-cols-3',
    fields: [
      {
        name: 'diurnalBaseRate',
        label: 'Base Rate (msg/s)',
        inputType: 'number',
        step: 'any',
        min: 0.01,
      },
      {
        name: 'diurnalPeakMultiplier',
        label: 'Peak Multiplier',
        inputType: 'number',
        step: '0.5',
        min: 1,
      },
      { name: 'diurnalPeakHour', label: 'Peak Hour (UTC)', inputType: 'number', min: 0, max: 23 },
    ],
  },
  [PushCadenceMode.THIN_PUSH]: {
    gridClass: 'sm:grid-cols-2',
    fields: [
      {
        name: 'thinInterval',
        label: 'Ping Interval (Seconds)',
        inputType: 'number',
        step: 'any',
        min: 0.01,
        hint: 'Seconds between lightweight ping events',
      },
    ],
  },
};

export function SimulatorPushCadenceFields({
  control,
  pushMode,
}: {
  readonly control: Control<SimulatorEntityFormValues>;
  readonly pushMode: PushCadenceModeValue;
}): React.JSX.Element {
  const activeSpec = PUSH_MODE_FIELDS[pushMode];

  return (
    <fieldset className="space-y-3 rounded-lg border border-border bg-card p-3.5">
      <legend className="flex items-center gap-1.5 px-1 text-xs font-semibold uppercase tracking-wider text-foreground">
        <Zap aria-hidden="true" className="h-4 w-4 text-brand-ink" />
        <span>Push Delivery Options</span>
      </legend>
      <p className="text-[11px] text-muted-foreground">
        Configure how simulated webhook events are emitted
      </p>

      <FormField
        control={control}
        name="pushMode"
        render={({ field }) => (
          <FormItem className="space-y-1.5">
            <FormLabel className="text-xs text-muted-foreground">Push Emission Mode</FormLabel>
            <Select value={field.value} onValueChange={field.onChange}>
              <FormControl>
                <SelectTrigger aria-label="Select Push Mode" className="h-8 text-xs font-medium">
                  <SelectValue />
                </SelectTrigger>
              </FormControl>
              <SelectContent>
                {PUSH_MODE_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FormMessage />
          </FormItem>
        )}
      />

      <div className={`grid grid-cols-1 gap-3 pt-1 ${activeSpec.gridClass}`}>
        {activeSpec.fields.map((descriptor) => (
          <FormField
            key={descriptor.name}
            control={control}
            name={descriptor.name}
            render={({ field }) => (
              <FormItem className="space-y-1">
                <FormLabel className="text-xs">{descriptor.label}</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    type={descriptor.inputType ?? 'text'}
                    step={descriptor.step}
                    min={descriptor.min}
                    max={descriptor.max}
                    placeholder={descriptor.placeholder}
                    className={`h-8 text-xs ${descriptor.mono ? 'font-mono' : ''}`}
                  />
                </FormControl>
                {descriptor.hint ? (
                  <p className="text-[10px] text-muted-foreground">{descriptor.hint}</p>
                ) : null}
                <FormMessage />
              </FormItem>
            )}
          />
        ))}
      </div>
    </fieldset>
  );
}
