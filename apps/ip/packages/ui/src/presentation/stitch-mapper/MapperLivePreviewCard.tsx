import { Card, CardContent, CardHeader, Input, Label, MonacoCodeViewer } from '@soopa/ui';
import { AlertTriangle, CheckCircle2, Code2 } from 'lucide-react';
import React from 'react';
import type { CanonicalModelDef } from '../../domain/field-mapping';
import type { UnresolvedGemField } from '../../domain/mapping-spec';
import { stringifyJsonPretty } from '../shared/status-mapping';

export interface MapperLivePreviewCardProps {
  readonly activeCanonicalModel: CanonicalModelDef;
  readonly targetTopic: string;
  readonly mappedCount: number;
  readonly requiredUnmappedCount: number;
  readonly liveProjectedOutput: unknown;
  readonly isServerVerified?: boolean;
  readonly unresolvedGemFields?: readonly UnresolvedGemField[];
  readonly gemSampleOverrides?: Readonly<Record<string, string>>;
  readonly onGemSampleOverrideChange?: (overrideKey: string, value: string) => void;
}

export function MapperLivePreviewCard({
  activeCanonicalModel,
  targetTopic,
  mappedCount,
  requiredUnmappedCount,
  liveProjectedOutput,
  isServerVerified = false,
  unresolvedGemFields = [],
  gemSampleOverrides = {},
  onGemSampleOverrideChange,
}: MapperLivePreviewCardProps): React.JSX.Element {
  return (
    <Card className="border-border">
      <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-brand-ink" />
          <span className="text-sm font-semibold">Live Preview</span>
          {isServerVerified ? (
            <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
              Backend Verified
            </span>
          ) : null}
        </div>
        {requiredUnmappedCount === 0 ? (
          <span className="flex items-center gap-1.5 text-[var(--status-healthy-fg)] text-xs font-medium">
            <CheckCircle2 className="h-3.5 w-3.5" />
            <span>Ready to Deploy</span>
          </span>
        ) : (
          <span className="text-[var(--status-warning-fg)] text-xs font-medium">
            {requiredUnmappedCount} required field(s) unmapped
          </span>
        )}
      </CardHeader>
      <CardContent className="px-4 pb-4 space-y-4">
        {unresolvedGemFields.length > 0 ? (
          <div
            role="status"
            className="rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] p-3 space-y-2.5"
          >
            <div className="flex items-start gap-2 text-xs text-[var(--status-warning-fg)]">
              <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <p className="font-semibold">
                  {unresolvedGemFields.length} GEM lookup field(s) unresolved in live preview
                </p>
                <p className="text-muted-foreground">
                  No crosswalk match was found for these sample IDs. Enter sample destination IDs
                  below and click Test Preview again, or confirm matches in Identity Crosswalk
                  (GEM).
                </p>
              </div>
            </div>
            {onGemSampleOverrideChange ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                {unresolvedGemFields.map((item) => {
                  const overrideKey = `${item.entityDomain}:${item.sourceValue}`;
                  return (
                    <div
                      key={`${item.targetField}:${overrideKey}`}
                      className="space-y-1 rounded-md border border-border bg-background p-2"
                    >
                      <Label
                        htmlFor={`gem-override-${item.targetField}`}
                        className="text-[11px] font-mono text-foreground"
                      >
                        {item.targetField} ({item.entityDomain} ← {item.sourceValue})
                      </Label>
                      <Input
                        id={`gem-override-${item.targetField}`}
                        value={gemSampleOverrides[overrideKey] ?? ''}
                        onChange={(e) => onGemSampleOverrideChange(overrideKey, e.target.value)}
                        placeholder="Sample destination ID..."
                        className="h-7 text-xs font-mono"
                      />
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-foreground">
                Source: {activeCanonicalModel.displayName}
              </span>
              <span className="font-mono text-muted-foreground text-[11px]">
                {activeCanonicalModel.canonicalEventType}
              </span>
            </div>
            <div className="rounded-lg border border-border overflow-hidden">
              <MonacoCodeViewer
                height={220}
                language="json"
                value={stringifyJsonPretty(activeCanonicalModel.defaultSampleRecord)}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-foreground">
                Destination: {targetTopic || 'Wire Output'}
              </span>
              <span className="font-mono text-muted-foreground text-[11px]">
                {mappedCount} active field(s)
              </span>
            </div>
            <div className="rounded-lg border border-border overflow-hidden">
              <MonacoCodeViewer
                height={220}
                language="json"
                value={stringifyJsonPretty(liveProjectedOutput)}
              />
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
