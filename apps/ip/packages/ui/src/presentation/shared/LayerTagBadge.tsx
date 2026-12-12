import React from 'react';
import { formatLayerLabel } from './status-mapping';

export function LayerTagBadge({ layer }: { readonly layer: string }): React.JSX.Element {
  return (
    <span className="inline-flex items-center rounded-md border border-border bg-secondary px-2 py-0.5 font-mono text-xs font-medium text-secondary-foreground">
      {formatLayerLabel(layer)}
    </span>
  );
}
