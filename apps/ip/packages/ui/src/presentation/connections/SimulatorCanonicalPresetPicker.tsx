import {
  Button,
  Input,
  Popover,
  PopoverContent,
  PopoverTrigger,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { Check, ChevronsUpDown, Database, Layers, Search } from 'lucide-react';
import React, { useId, useMemo, useState } from 'react';
import type { SimulatorCanonicalPreset } from '../../domain/simulator';

export interface SimulatorCanonicalPresetPickerProps {
  readonly presets: readonly SimulatorCanonicalPreset[];
  readonly selectedPresetType: string | null;
  readonly isLoading?: boolean;
  readonly problemMessage?: string | null;
  readonly disabled?: boolean;
  readonly onSelectPreset: (preset: SimulatorCanonicalPreset | null) => void;
}

export function SimulatorCanonicalPresetPicker({
  presets,
  selectedPresetType,
  isLoading = false,
  problemMessage = null,
  disabled = false,
  onSelectPreset,
}: SimulatorCanonicalPresetPickerProps): React.JSX.Element {
  const listboxId = useId();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');

  const selectedPreset = useMemo(
    () => presets.find((p) => p.canonicalType === selectedPresetType) ?? null,
    [presets, selectedPresetType],
  );

  const filteredPresets = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return presets;
    return presets.filter(
      (p) =>
        p.displayName.toLowerCase().includes(q) ||
        p.canonicalType.toLowerCase().includes(q) ||
        p.tableName.toLowerCase().includes(q) ||
        p.streamName.toLowerCase().includes(q) ||
        p.domain.toLowerCase().includes(q),
    );
  }, [presets, search]);

  return (
    <div className="space-y-2 rounded-lg border border-border/80 bg-muted/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-medium text-foreground">Target Normalized Entity</p>
          <p className="text-[11px] text-muted-foreground">
            Pick a predefined canonical table to auto-fill stream name, primary key, and blueprint,
            or choose Custom for a Replica-Only (Tier B) entity.
          </p>
        </div>
        {selectedPreset ? (
          <StatusBadge
            tone={StatusTone.REPLAY}
            label={`Writes to: public.${selectedPreset.tableName}`}
          />
        ) : (
          <StatusBadge tone={StatusTone.NEUTRAL} label="Tier B: Replica Only" />
        )}
      </div>

      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            aria-controls={listboxId}
            aria-label="Target Normalized Entity"
            disabled={disabled || isLoading}
            className="w-full justify-between text-left font-normal"
          >
            <span className="flex items-center gap-2 truncate">
              {selectedPreset ? (
                <>
                  <Database aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-primary" />
                  <span className="truncate font-medium text-foreground">
                    {selectedPreset.displayName}
                  </span>
                  <span className="truncate font-mono text-[11px] text-muted-foreground">
                    ({selectedPreset.streamName} &rarr; {selectedPreset.tableName})
                  </span>
                </>
              ) : (
                <>
                  <Layers
                    aria-hidden="true"
                    className="h-3.5 w-3.5 shrink-0 text-muted-foreground"
                  />
                  <span className="text-muted-foreground">
                    {isLoading
                      ? 'Loading normalized entities...'
                      : 'Custom / Replica-Only (Tier B) — or search normalized entities...'}
                  </span>
                </>
              )}
            </span>
            <ChevronsUpDown aria-hidden="true" className="ml-2 h-4 w-4 shrink-0 opacity-60" />
          </Button>
        </PopoverTrigger>

        <PopoverContent align="start" className="w-[var(--radix-popover-trigger-width)] p-2">
          <div className="relative mb-2">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground"
            />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by entity name, table name, stream, or domain..."
              aria-label="Search normalized entities"
              className="h-8 pl-8 text-xs"
              autoFocus
            />
          </div>

          <div
            id={listboxId}
            role="listbox"
            aria-label="Normalized entity presets"
            className="max-h-64 space-y-1 overflow-y-auto"
          >
            <button
              type="button"
              role="option"
              aria-selected={selectedPreset === null}
              onClick={() => {
                onSelectPreset(null);
                setOpen(false);
                setSearch('');
              }}
              className={`flex w-full items-start justify-between gap-2 rounded-md px-2.5 py-2 text-left text-xs transition-colors hover:bg-muted ${
                selectedPreset === null ? 'bg-muted/70' : ''
              }`}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 font-medium text-foreground">
                  <Layers aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                  <span>Custom / Replica-Only Entity (Tier B)</span>
                </div>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Define any custom stream name &amp; JSON blueprint (stops at L2 replica_records).
                </p>
              </div>
              {selectedPreset === null ? (
                <Check aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
              ) : null}
            </button>

            {filteredPresets.length === 0 ? (
              <p className="px-2.5 py-3 text-center text-xs text-muted-foreground">
                No normalized entities match &ldquo;{search}&rdquo;.
              </p>
            ) : (
              filteredPresets.map((preset) => {
                const isSelected = selectedPreset?.canonicalType === preset.canonicalType;
                return (
                  <button
                    key={preset.canonicalType}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onClick={() => {
                      onSelectPreset(preset);
                      setOpen(false);
                      setSearch('');
                    }}
                    className={`flex w-full items-start justify-between gap-2 rounded-md px-2.5 py-2 text-left text-xs transition-colors hover:bg-muted ${
                      isSelected ? 'bg-primary/10' : ''
                    }`}
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Database
                          aria-hidden="true"
                          className="h-3.5 w-3.5 shrink-0 text-primary"
                        />
                        <span className="font-medium text-foreground">{preset.displayName}</span>
                        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
                          {preset.domain}
                        </span>
                      </div>
                      <p className="font-mono text-[11px] text-muted-foreground">
                        stream: <span className="text-foreground">{preset.streamName}</span> &bull;
                        table: <span className="text-foreground">{preset.tableName}</span> &bull;
                        pk: <span className="text-foreground">{preset.primaryKey}</span>
                      </p>
                      <p className="text-[11px] text-muted-foreground">{preset.description}</p>
                    </div>
                    {isSelected ? (
                      <Check
                        aria-hidden="true"
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary"
                      />
                    ) : null}
                  </button>
                );
              })
            )}
          </div>
        </PopoverContent>
      </Popover>
      {problemMessage ? (
        <p role="alert" className="text-[11px] text-destructive">
          Could not load normalized entity presets: {problemMessage}
        </p>
      ) : null}
    </div>
  );
}
