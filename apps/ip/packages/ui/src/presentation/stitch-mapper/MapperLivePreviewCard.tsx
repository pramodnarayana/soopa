import { Card, CardContent, CardHeader, MonacoCodeViewer } from '@soopa/ui';
import { CheckCircle2, Code2 } from 'lucide-react';
import React from 'react';
import type { CanonicalModelDef } from '../../domain/field-mapping';
import { stringifyJsonPretty } from '../shared/status-mapping';

export interface MapperLivePreviewCardProps {
  readonly activeCanonicalModel: CanonicalModelDef;
  readonly targetTopic: string;
  readonly mappedCount: number;
  readonly requiredUnmappedCount: number;
  readonly liveProjectedOutput: unknown;
}

export function MapperLivePreviewCard({
  activeCanonicalModel,
  targetTopic,
  mappedCount,
  requiredUnmappedCount,
  liveProjectedOutput,
}: MapperLivePreviewCardProps): React.JSX.Element {
  return (
    <Card className="border-border">
      <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-brand-ink" />
          <span className="text-sm font-semibold">Live Preview</span>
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
      <CardContent className="px-4 pb-4">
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
