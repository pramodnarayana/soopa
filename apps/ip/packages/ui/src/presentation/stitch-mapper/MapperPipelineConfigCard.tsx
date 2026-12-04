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
import React from 'react';
import type { Connection } from '../../domain/connection';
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
  return (
    <Card className="border-border">
      <CardContent className="pt-4 pb-4 space-y-4">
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
                    {selectedSourceConnection
                      ? `${selectedSourceConnection.name} (${selectedSourceConnection.appId})`
                      : undefined}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {connections.map((conn) => (
                    <SelectItem key={conn.id} value={conn.id}>
                      {conn.name} ({conn.appId})
                    </SelectItem>
                  ))}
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
                    {selectedTargetConnection
                      ? `${selectedTargetConnection.name} (${selectedTargetConnection.appId})`
                      : undefined}
                  </SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {connections.map((conn) => (
                    <SelectItem key={conn.id} value={conn.id}>
                      {conn.name} ({conn.appId})
                    </SelectItem>
                  ))}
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
