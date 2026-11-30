import type { LocalAs2Profile } from '../types';

export interface StationEnvironmentSwitchProps {
  readonly selectedStation: string;
  readonly onSelectStation: (stationKey: string) => void;
  readonly primaryProdProfile: LocalAs2Profile | undefined;
  readonly primaryTestProfile: LocalAs2Profile | undefined;
  readonly additionalProfiles: readonly LocalAs2Profile[];
  readonly disabled: boolean;
}

export function StationEnvironmentSwitch({
  selectedStation,
  onSelectStation,
  primaryProdProfile,
  primaryTestProfile,
  additionalProfiles,
  disabled,
}: StationEnvironmentSwitchProps) {
  return (
    <div
      role="group"
      aria-label="AS2 station environment"
      className="inline-flex flex-wrap items-center rounded-lg border border-border bg-muted/60 p-0.5"
    >
      <button
        type="button"
        disabled={disabled}
        aria-pressed={selectedStation === 'PROD'}
        onClick={() => onSelectStation('PROD')}
        className={`inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 ${
          selectedStation === 'PROD'
            ? 'bg-background text-foreground shadow-2xs'
            : 'text-muted-foreground hover:text-foreground'
        }`}
      >
        <span
          aria-hidden="true"
          className={`h-1.5 w-1.5 rounded-full ${
            primaryProdProfile?.active ? 'bg-[var(--status-healthy-fg)]' : 'bg-muted-foreground/40'
          }`}
        />
        Production
      </button>

      <button
        type="button"
        disabled={disabled}
        aria-pressed={selectedStation === 'TEST'}
        onClick={() => onSelectStation('TEST')}
        className={`inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 ${
          selectedStation === 'TEST'
            ? 'bg-background text-foreground shadow-2xs'
            : 'text-muted-foreground hover:text-foreground'
        }`}
      >
        <span
          aria-hidden="true"
          className={`h-1.5 w-1.5 rounded-full ${
            primaryTestProfile?.active ? 'bg-[var(--status-healthy-fg)]' : 'bg-muted-foreground/40'
          }`}
        />
        Test
      </button>

      {additionalProfiles.map((extra) => {
        const isSelected = selectedStation === extra.id;
        return (
          <button
            key={extra.id}
            type="button"
            disabled={disabled}
            aria-pressed={isSelected}
            onClick={() => onSelectStation(extra.id)}
            className={`inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 ${
              isSelected
                ? 'bg-background text-foreground shadow-2xs'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <span>{extra.name}</span>
            <span className="font-mono text-[10px] text-muted-foreground">{extra.environment}</span>
          </button>
        );
      })}
    </div>
  );
}
