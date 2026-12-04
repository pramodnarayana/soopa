import { CopyableIdPill, StatusBadge } from '@soopa/ui';
import { ArrowRight, KeyRound } from 'lucide-react';
import React from 'react';
import { GemMatchStatus } from '../../domain/enums';
import type { GlobalEntityMapEntry } from '../../domain/trace';
import { mapGemMatchStatusTone } from './status-mapping';

export interface GemRosettaStripProps {
  readonly mappings: readonly GlobalEntityMapEntry[];
}

export function GemRosettaStrip({ mappings }: GemRosettaStripProps) {
  if (mappings.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border bg-muted/30 p-4 text-xs text-muted-foreground">
        No GlobalEntityMap (GEM) cross-references recorded on this trace yet.
      </div>
    );
  }

  return (
    <div className="space-y-2.5">
      {mappings.map((gem) => {
        const matchStatus =
          gem.matchStatus ??
          (gem.destEntityId ? GemMatchStatus.AUTO_MATCHED : GemMatchStatus.UNMATCHED);
        return (
          <div
            key={gem.id}
            className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-accent/40 px-4 py-3 text-xs"
          >
            <span className="inline-flex items-center gap-1.5 rounded-md bg-primary px-2 py-0.5 font-semibold text-primary-foreground">
              <KeyRound className="h-3.5 w-3.5" />
              <span>{gem.entityDomain}</span>
            </span>

            <StatusBadge label={matchStatus} tone={mapGemMatchStatusTone(matchStatus)} />

            {gem.naturalKey ? (
              <span className="rounded-md bg-muted px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                Key: {gem.naturalKey}
              </span>
            ) : null}

            <CopyableIdPill
              value={gem.sourceEntityId}
              prefixLabel={`Src (${gem.sourceConnectionId.slice(0, 8)})`}
            />

            <ArrowRight aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />

            <CopyableIdPill value={gem.canonicalId} prefixLabel="Global Entity ID" />

            <ArrowRight aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />

            {gem.destEntityId ? (
              <CopyableIdPill
                value={gem.destEntityId}
                prefixLabel={`Dest (${(gem.destConnectionId ?? 'ext').slice(0, 8)})`}
              />
            ) : (
              <span className="rounded-md border border-dashed border-border px-2 py-0.5 text-muted-foreground">
                Pending Destination Binding
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
