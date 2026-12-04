import {
  Card,
  CardContent,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui';
import { ArrowRight } from 'lucide-react';
import React from 'react';
import type { CatalogAppSummary } from '../../domain/catalog';
import type { Connection } from '../../domain/connection';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { CUSTOM_SCHEMA_SENTINEL } from './mapper-constants';

export interface MapperSourceEntityOption {
  readonly streamName: string;
  readonly label: string;
}

export interface MapperDestinationOption {
  readonly value: string;
  readonly label: string;
}

export interface MapperPipelineConfigCardProps {
  readonly stitchName: string;
  readonly onStitchNameChange: (name: string) => void;
  readonly connections: readonly Connection[];
  readonly catalogAppsById?: ReadonlyMap<string, CatalogAppSummary>;
  readonly sourceConnectionId: string;
  readonly selectedSourceConnection?: Connection;
  readonly onSourceConnectionChange: (connectionId: string) => void;
  readonly streamName: string;
  readonly selectedEntity?: MapperSourceEntityOption;
  readonly availableEntities: readonly MapperSourceEntityOption[];
  readonly onStreamNameChange: (streamName: string) => void;
  readonly targetConnectionId: string;
  readonly selectedTargetConnection?: Connection;
  readonly onTargetConnectionChange: (connectionId: string) => void;
  readonly targetTopic: string;
  readonly availableDestinationEntities: readonly MapperDestinationOption[];
  readonly onTargetTopicChange: (topic: string) => void;
  readonly onRequestCustomSchema: () => void;
}

export function MapperPipelineConfigCard({
  stitchName,
  onStitchNameChange,
  connections,
  catalogAppsById,
  sourceConnectionId,
  selectedSourceConnection,
  onSourceConnectionChange,
  streamName,
  selectedEntity,
  availableEntities,
  onStreamNameChange,
  targetConnectionId,
  selectedTargetConnection,
  onTargetConnectionChange,
  targetTopic,
  availableDestinationEntities,
  onTargetTopicChange,
  onRequestCustomSchema,
}: MapperPipelineConfigCardProps): React.JSX.Element {
  const sourceCatalogApp = selectedSourceConnection
    ? catalogAppsById?.get(selectedSourceConnection.appId)
    : undefined;
  const targetCatalogApp = selectedTargetConnection
    ? catalogAppsById?.get(selectedTargetConnection.appId)
    : undefined;

  return (
    <Card className="border-border">
      <CardContent className="pt-4 pb-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/70 bg-muted/25 px-3.5 py-2.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <ConnectorIcon
              appId={selectedSourceConnection?.appId}
              displayName={selectedSourceConnection?.name ?? 'Source'}
              iconUrl={sourceCatalogApp?.iconUrl}
              category={sourceCatalogApp?.category}
              runtimeArchitecture={sourceCatalogApp?.runtimeArchitecture}
              size="sm"
            />
            <div className="min-w-0">
              <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                Source
              </div>
              <div className="truncate text-xs font-semibold text-foreground">
                {selectedSourceConnection ? selectedSourceConnection.name : 'Select source'}
                {selectedEntity ? (
                  <span className="ml-1.5 font-mono font-normal text-muted-foreground">
                    · {selectedEntity.streamName}
                  </span>
                ) : null}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 text-muted-foreground">
            <span className="hidden sm:inline-block h-px w-8 bg-border" aria-hidden="true" />
            <ArrowRight aria-hidden="true" className="h-4 w-4 text-primary" />
            <span className="hidden sm:inline-block h-px w-8 bg-border" aria-hidden="true" />
          </div>

          <div className="flex items-center gap-2.5 min-w-0">
            <ConnectorIcon
              appId={selectedTargetConnection?.appId}
              displayName={selectedTargetConnection?.name ?? 'Destination'}
              iconUrl={targetCatalogApp?.iconUrl}
              category={targetCatalogApp?.category}
              runtimeArchitecture={targetCatalogApp?.runtimeArchitecture}
              size="sm"
            />
            <div className="min-w-0">
              <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                Destination
              </div>
              <div className="truncate text-xs font-semibold text-foreground">
                {selectedTargetConnection ? selectedTargetConnection.name : 'Select destination'}
                {targetTopic ? (
                  <span className="ml-1.5 font-mono font-normal text-muted-foreground">
                    · {targetTopic}
                  </span>
                ) : null}
              </div>
            </div>
          </div>
        </div>

        <div className="space-y-1.5 border-b border-border/60 pb-3.5">
          <div className="flex items-center justify-between">
            <Label htmlFor="stitch-pipeline-name" className="text-xs font-semibold">
              Stitch Pipeline Name
            </Label>
            <span className="text-[11px] text-muted-foreground">
              Human-readable identifier for monitoring &amp; orchestration
            </span>
          </div>
          <Input
            id="stitch-pipeline-name"
            placeholder="e.g. Inbound Device Telemetry to Target Queue Wire Sync"
            value={stitchName}
            onChange={(e) => onStitchNameChange(e.target.value)}
            className="h-9 text-xs font-medium"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-start">
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">Source Connection</Label>
              <Select value={sourceConnectionId} onValueChange={onSourceConnectionChange}>
                <SelectTrigger aria-label="Source connection" className="h-9 text-xs">
                  <SelectValue placeholder="Select connection...">
                    {selectedSourceConnection ? (
                      <span className="inline-flex items-center gap-2 truncate">
                        <ConnectorIcon
                          appId={selectedSourceConnection.appId}
                          displayName={selectedSourceConnection.name}
                          iconUrl={sourceCatalogApp?.iconUrl}
                          category={sourceCatalogApp?.category}
                          runtimeArchitecture={sourceCatalogApp?.runtimeArchitecture}
                          size="xs"
                        />
                        <span className="truncate">
                          {selectedSourceConnection.name} ({selectedSourceConnection.appId})
                        </span>
                      </span>
                    ) : undefined}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {connections.map((conn) => {
                    const catalogApp = catalogAppsById?.get(conn.appId);
                    return (
                      <SelectItem key={conn.id} value={conn.id}>
                        <span className="inline-flex items-center gap-2">
                          <ConnectorIcon
                            appId={conn.appId}
                            displayName={conn.name}
                            iconUrl={catalogApp?.iconUrl}
                            category={catalogApp?.category}
                            runtimeArchitecture={catalogApp?.runtimeArchitecture}
                            size="xs"
                          />
                          <span>
                            {conn.name} ({conn.appId})
                          </span>
                        </span>
                      </SelectItem>
                    );
                  })}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">Entity</Label>
              <Select
                value={streamName}
                onValueChange={onStreamNameChange}
                disabled={!sourceConnectionId || availableEntities.length === 0}
              >
                <SelectTrigger aria-label="Source entity" className="h-9 text-xs">
                  <SelectValue
                    placeholder={
                      !sourceConnectionId
                        ? 'Select source connection first'
                        : availableEntities.length === 0
                          ? 'No entities available'
                          : 'Select entity...'
                    }
                  >
                    {selectedEntity?.label}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {availableEntities.map((ent) => (
                    <SelectItem key={ent.streamName} value={ent.streamName}>
                      {ent.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">Destination Connection</Label>
              <Select value={targetConnectionId} onValueChange={onTargetConnectionChange}>
                <SelectTrigger aria-label="Destination connection" className="h-9 text-xs">
                  <SelectValue placeholder="Select destination...">
                    {selectedTargetConnection ? (
                      <span className="inline-flex items-center gap-2 truncate">
                        <ConnectorIcon
                          appId={selectedTargetConnection.appId}
                          displayName={selectedTargetConnection.name}
                          iconUrl={targetCatalogApp?.iconUrl}
                          category={targetCatalogApp?.category}
                          runtimeArchitecture={targetCatalogApp?.runtimeArchitecture}
                          size="xs"
                        />
                        <span className="truncate">
                          {selectedTargetConnection.name} ({selectedTargetConnection.appId})
                        </span>
                      </span>
                    ) : undefined}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {connections.map((conn) => {
                    const catalogApp = catalogAppsById?.get(conn.appId);
                    return (
                      <SelectItem key={conn.id} value={conn.id}>
                        <span className="inline-flex items-center gap-2">
                          <ConnectorIcon
                            appId={conn.appId}
                            displayName={conn.name}
                            iconUrl={catalogApp?.iconUrl}
                            category={catalogApp?.category}
                            runtimeArchitecture={catalogApp?.runtimeArchitecture}
                            size="xs"
                          />
                          <span>
                            {conn.name} ({conn.appId})
                          </span>
                        </span>
                      </SelectItem>
                    );
                  })}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label className="text-xs font-semibold">
                Destination Entity / Topic / Directory
              </Label>
              <Select
                value={targetTopic}
                onValueChange={(val) => {
                  if (val === CUSTOM_SCHEMA_SENTINEL) {
                    onRequestCustomSchema();
                    return;
                  }
                  onTargetTopicChange(val);
                }}
                disabled={!targetConnectionId}
              >
                <SelectTrigger aria-label="Destination entity or topic" className="h-9 text-xs">
                  <SelectValue
                    placeholder={
                      !targetConnectionId
                        ? 'Select destination connection first'
                        : 'Select destination entity or topic...'
                    }
                  >
                    {targetTopic || undefined}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {availableDestinationEntities.map((dest) => (
                    <SelectItem key={dest.value} value={dest.value}>
                      {dest.label}
                    </SelectItem>
                  ))}
                  <SelectItem
                    value={CUSTOM_SCHEMA_SENTINEL}
                    className="font-medium text-brand-ink border-t border-border mt-1 pt-1.5"
                  >
                    Custom Schema
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
