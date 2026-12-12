import {
  Badge,
  Button,
  cn,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  Switch,
} from '@soopa/ui';
import { Check, Sparkles, X } from 'lucide-react';
import React, { useMemo } from 'react';
import type { CatalogAppSummary } from '../../domain/catalog';
import type { Connection } from '../../domain/connection';
import { BlueprintTriggerMode, ConfigFieldType, SlotCardinality } from '../../domain/enums';
import type { MappingSpec } from '../../domain/mapping-spec';
import {
  type BlueprintConfigFieldSpec,
  type BlueprintSummary,
  type ConnectionSlotSpec,
  isConnectionEligibleForSlot,
  type StitchCondition,
  type TenantHubEntity,
} from '../../domain/stitch';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { mapConnectionStatusTone } from '../shared/status-mapping';
import { ConditionRuleBuilder } from './ConditionRuleBuilder';

const NONE_OPTION_VALUE = '__none__';

export interface StitchBindingFieldsProps {
  readonly blueprint: BlueprintSummary;
  readonly connections: readonly Connection[];
  readonly catalogAppsById: ReadonlyMap<string, CatalogAppSummary>;
  readonly hubEntities: readonly TenantHubEntity[];
  readonly mappingSpecs: readonly MappingSpec[];
  readonly bindings: Readonly<Record<string, readonly string[]>>;
  readonly onBindingsChange: (next: Record<string, readonly string[]>) => void;
  readonly sourceConnectionEntityId: string | null;
  readonly onSourceConnectionEntityIdChange: (entityId: string | null) => void;
  readonly mappingSpecId: string | null;
  readonly onMappingSpecIdChange: (specId: string | null) => void;
  readonly condition: StitchCondition | null;
  readonly onConditionChange: (next: StitchCondition | null) => void;
  readonly config: Readonly<Record<string, unknown>>;
  readonly onConfigChange: (next: Record<string, unknown>) => void;
  readonly onOpenFieldMapper?: () => void;
  readonly validationErrors?: Readonly<Record<string, string>>;
}

function SingleConnectionSlotField({
  slot,
  eligibleConnections,
  catalogAppsById,
  selectedIds,
  onChange,
  error,
}: {
  readonly slot: ConnectionSlotSpec;
  readonly eligibleConnections: readonly Connection[];
  readonly catalogAppsById: ReadonlyMap<string, CatalogAppSummary>;
  readonly selectedIds: readonly string[];
  readonly onChange: (nextIds: readonly string[]) => void;
  readonly error?: string;
}): React.JSX.Element {
  const currentId = selectedIds[0] ?? NONE_OPTION_VALUE;
  const selectedConn =
    currentId !== NONE_OPTION_VALUE
      ? eligibleConnections.find((c) => c.id === currentId)
      : undefined;
  const selectedApp = selectedConn ? catalogAppsById.get(selectedConn.appId) : undefined;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={`slot-${slot.key}`} className="text-xs font-medium">
          {slot.label}
          {slot.required ? <span className="ml-1 text-destructive">*</span> : null}
        </Label>
        <Badge variant="outline" className="text-[10px] font-normal">
          {slot.role}
        </Badge>
      </div>
      <Select
        value={currentId}
        onValueChange={(val) => {
          onChange(val === NONE_OPTION_VALUE ? [] : [val]);
        }}
      >
        <SelectTrigger
          id={`slot-${slot.key}`}
          aria-label={`Select ${slot.label}`}
          className={cn(error && 'border-destructive')}
        >
          <SelectValue placeholder={`Choose ${slot.label.toLowerCase()}`}>
            {selectedConn ? (
              <span className="inline-flex items-center gap-2 truncate">
                <ConnectorIcon
                  appId={selectedConn.appId}
                  displayName={selectedConn.name}
                  iconUrl={selectedApp?.iconUrl}
                  category={selectedApp?.category}
                  runtimeArchitecture={selectedApp?.runtimeArchitecture}
                  size="xs"
                />
                <span className="truncate">{selectedConn.name}</span>
              </span>
            ) : currentId === NONE_OPTION_VALUE ? (
              slot.required ? (
                `Select ${slot.label.toLowerCase()}...`
              ) : (
                'None'
              )
            ) : undefined}
          </SelectValue>
        </SelectTrigger>
        <SelectContent>
          {!slot.required ? <SelectItem value={NONE_OPTION_VALUE}>None</SelectItem> : null}
          {eligibleConnections.map((conn) => {
            const app = catalogAppsById.get(conn.appId);
            return (
              <SelectItem key={conn.id} value={conn.id}>
                <span className="inline-flex items-center gap-2">
                  <ConnectorIcon
                    appId={conn.appId}
                    displayName={conn.name}
                    iconUrl={app?.iconUrl}
                    category={app?.category}
                    runtimeArchitecture={app?.runtimeArchitecture}
                    size="xs"
                  />
                  <span>{conn.name}</span>
                  <StatusBadge label={conn.status} tone={mapConnectionStatusTone(conn.status)} />
                </span>
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
      {slot.description ? (
        <p className="text-xs text-muted-foreground">{slot.description}</p>
      ) : null}
      {eligibleConnections.length === 0 ? (
        <p className="text-xs text-muted-foreground italic">
          No matching connections configured yet for this slot.
        </p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

function MultiConnectionSlotField({
  slot,
  eligibleConnections,
  catalogAppsById,
  selectedIds,
  onChange,
  error,
}: {
  readonly slot: ConnectionSlotSpec;
  readonly eligibleConnections: readonly Connection[];
  readonly catalogAppsById: ReadonlyMap<string, CatalogAppSummary>;
  readonly selectedIds: readonly string[];
  readonly onChange: (nextIds: readonly string[]) => void;
  readonly error?: string;
}): React.JSX.Element {
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const toggleConnection = (connectionId: string): void => {
    if (selectedSet.has(connectionId)) {
      onChange(selectedIds.filter((id) => id !== connectionId));
    } else {
      onChange([...selectedIds, connectionId]);
    }
  };

  return (
    <div className="space-y-2 sm:col-span-2">
      <div className="flex items-center justify-between gap-2">
        <Label className="text-xs font-medium">
          {slot.label}
          {slot.required ? <span className="ml-1 text-destructive">*</span> : null}
        </Label>
        <div className="flex items-center gap-1.5">
          <Badge variant="secondary" className="text-[10px] font-normal">
            {selectedIds.length} selected
          </Badge>
          <Badge variant="outline" className="text-[10px] font-normal">
            Multi · {slot.role}
          </Badge>
        </div>
      </div>

      {slot.description ? (
        <p className="text-xs text-muted-foreground">{slot.description}</p>
      ) : null}

      {selectedIds.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {selectedIds.map((connId) => {
            const conn = eligibleConnections.find((c) => c.id === connId);
            const app = conn ? catalogAppsById.get(conn.appId) : undefined;
            return (
              <span
                key={connId}
                className="inline-flex items-center gap-1.5 rounded-full border border-primary/30 bg-primary/10 px-2.5 py-1 text-xs text-foreground"
              >
                {conn ? (
                  <ConnectorIcon
                    appId={conn.appId}
                    displayName={conn.name}
                    iconUrl={app?.iconUrl}
                    category={app?.category}
                    runtimeArchitecture={app?.runtimeArchitecture}
                    size="xs"
                  />
                ) : null}
                <span>{conn?.name ?? connId}</span>
                <button
                  type="button"
                  aria-label={`Remove ${conn?.name ?? connId} from ${slot.label}`}
                  onClick={() => toggleConnection(connId)}
                  className="rounded-full p-0.5 text-muted-foreground hover:bg-background/60 hover:text-foreground"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            );
          })}
        </div>
      ) : null}

      {eligibleConnections.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border p-3 text-xs text-muted-foreground">
          No eligible connections available for {slot.label}.
        </div>
      ) : (
        <div
          role="group"
          aria-label={slot.label}
          className={cn(
            'grid grid-cols-1 gap-2 rounded-lg border border-border bg-muted/15 p-2.5 sm:grid-cols-2',
            error && 'border-destructive',
          )}
        >
          {eligibleConnections.map((conn) => {
            const isSelected = selectedSet.has(conn.id);
            const app = catalogAppsById.get(conn.appId);
            return (
              <Button
                key={conn.id}
                type="button"
                variant={isSelected ? 'secondary' : 'outline'}
                size="sm"
                aria-pressed={isSelected}
                onClick={() => toggleConnection(conn.id)}
                className={cn(
                  'h-auto justify-between gap-2 px-3 py-2 text-left text-xs',
                  isSelected && 'border-primary/50 bg-primary/10',
                )}
              >
                <span className="inline-flex min-w-0 items-center gap-2">
                  <ConnectorIcon
                    appId={conn.appId}
                    displayName={conn.name}
                    iconUrl={app?.iconUrl}
                    category={app?.category}
                    runtimeArchitecture={app?.runtimeArchitecture}
                    size="xs"
                  />
                  <span className="truncate font-medium">{conn.name}</span>
                </span>
                <span className="inline-flex shrink-0 items-center gap-1.5">
                  <StatusBadge label={conn.status} tone={mapConnectionStatusTone(conn.status)} />
                  {isSelected ? <Check className="h-3.5 w-3.5 text-brand-ink" /> : null}
                </span>
              </Button>
            );
          })}
        </div>
      )}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

function ConfigFieldControl({
  field,
  value,
  onChange,
  error,
}: {
  readonly field: BlueprintConfigFieldSpec;
  readonly value: unknown;
  readonly onChange: (next: unknown) => void;
  readonly error?: string;
}): React.JSX.Element {
  const inputId = `bp-cfg-${field.key}`;

  if (field.fieldType === ConfigFieldType.BOOLEAN) {
    const checked = typeof value === 'boolean' ? value : Boolean(field.defaultValue);
    return (
      <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-muted/20 p-3 sm:col-span-2">
        <div className="space-y-0.5">
          <Label htmlFor={inputId} className="text-xs font-medium">
            {field.label}
          </Label>
          {field.description ? (
            <p className="text-xs text-muted-foreground">{field.description}</p>
          ) : null}
        </div>
        <Switch id={inputId} checked={checked} onCheckedChange={onChange} />
      </div>
    );
  }

  if (field.fieldType === ConfigFieldType.SELECT) {
    const selectedVal =
      typeof value === 'string' && value.length > 0
        ? value
        : typeof field.defaultValue === 'string'
          ? field.defaultValue
          : '';
    return (
      <div className="space-y-1.5">
        <Label htmlFor={inputId} className="text-xs font-medium">
          {field.label}
          {field.required ? <span className="ml-1 text-destructive">*</span> : null}
        </Label>
        <Select value={selectedVal} onValueChange={onChange}>
          <SelectTrigger id={inputId} aria-label={field.label}>
            <SelectValue placeholder={`Select ${field.label.toLowerCase()}`} />
          </SelectTrigger>
          <SelectContent>
            {field.enumValues.map((option) => (
              <SelectItem key={option} value={option}>
                {option}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {field.description ? (
          <p className="text-xs text-muted-foreground">{field.description}</p>
        ) : null}
        {error ? <p className="text-xs text-destructive">{error}</p> : null}
      </div>
    );
  }

  if (field.fieldType === ConfigFieldType.INTEGER) {
    const strVal =
      value !== undefined && value !== null
        ? String(value)
        : field.defaultValue !== undefined && field.defaultValue !== null
          ? String(field.defaultValue)
          : '';
    return (
      <div className="space-y-1.5">
        <Label htmlFor={inputId} className="text-xs font-medium">
          {field.label}
          {field.required ? <span className="ml-1 text-destructive">*</span> : null}
        </Label>
        <Input
          id={inputId}
          type="number"
          min={field.minValue ?? undefined}
          max={field.maxValue ?? undefined}
          value={strVal}
          onChange={(e) => {
            const raw = e.target.value.trim();
            if (raw === '') {
              onChange(undefined);
            } else {
              const parsed = Number.parseInt(raw, 10);
              onChange(Number.isNaN(parsed) ? raw : parsed);
            }
          }}
          className={cn(error && 'border-destructive')}
        />
        {field.description ? (
          <p className="text-xs text-muted-foreground">{field.description}</p>
        ) : null}
        {error ? <p className="text-xs text-destructive">{error}</p> : null}
      </div>
    );
  }

  const strVal =
    typeof value === 'string'
      ? value
      : typeof field.defaultValue === 'string'
        ? field.defaultValue
        : '';
  return (
    <div className="space-y-1.5">
      <Label htmlFor={inputId} className="text-xs font-medium">
        {field.label}
        {field.required ? <span className="ml-1 text-destructive">*</span> : null}
      </Label>
      <Input
        id={inputId}
        type="text"
        value={strVal}
        onChange={(e) => onChange(e.target.value)}
        placeholder={typeof field.defaultValue === 'string' ? field.defaultValue : undefined}
        className={cn(error && 'border-destructive')}
      />
      {field.description ? (
        <p className="text-xs text-muted-foreground">{field.description}</p>
      ) : null}
      {error ? <p className="text-xs text-destructive">{error}</p> : null}
    </div>
  );
}

export function StitchBindingFields({
  blueprint,
  connections,
  catalogAppsById,
  hubEntities,
  mappingSpecs,
  bindings,
  onBindingsChange,
  sourceConnectionEntityId,
  onSourceConnectionEntityIdChange,
  mappingSpecId,
  onMappingSpecIdChange,
  condition,
  onConditionChange,
  config,
  onConfigChange,
  onOpenFieldMapper,
  validationErrors = {},
}: StitchBindingFieldsProps): React.JSX.Element {
  const selectedHubEntity = useMemo(
    () => hubEntities.find((e) => e.entityId === sourceConnectionEntityId) ?? null,
    [hubEntities, sourceConnectionEntityId],
  );

  const mappingTargetConnectionId = useMemo(() => {
    const slotKey = blueprint.mappingTargetSlotKey;
    if (!slotKey) return null;
    return bindings[slotKey]?.[0] ?? null;
  }, [blueprint.mappingTargetSlotKey, bindings]);

  const compatibleMappingSpecs = useMemo(() => {
    const expectedEventType =
      selectedHubEntity?.eventType ?? blueprint.eventRoutes[0]?.canonicalEventType ?? null;
    return mappingSpecs.filter((spec) => {
      if (!spec.isActive) return false;
      if (mappingTargetConnectionId && spec.targetConnectionId !== mappingTargetConnectionId) {
        return false;
      }
      if (expectedEventType && spec.sourceType !== expectedEventType) {
        return false;
      }
      return true;
    });
  }, [mappingSpecs, mappingTargetConnectionId, selectedHubEntity, blueprint.eventRoutes]);

  const handleSlotChange = (slotKey: string, nextIds: readonly string[]): void => {
    onBindingsChange({
      ...bindings,
      [slotKey]: nextIds,
    });
  };

  const handleConfigFieldChange = (fieldKey: string, nextVal: unknown): void => {
    const nextConfig: Record<string, unknown> = { ...config };
    if (nextVal === undefined) {
      delete nextConfig[fieldKey];
    } else {
      nextConfig[fieldKey] = nextVal;
    }
    onConfigChange(nextConfig);
  };

  return (
    <div className="space-y-6">
      {blueprint.triggerMode === BlueprintTriggerMode.HUB_ENTITY_PICKER ? (
        <div className="space-y-1.5">
          <Label htmlFor="stitch-hub-entity" className="text-xs font-medium">
            Source Hub Entity<span className="ml-1 text-destructive">*</span>
          </Label>
          <Select
            value={sourceConnectionEntityId ?? NONE_OPTION_VALUE}
            onValueChange={(val) => {
              onSourceConnectionEntityIdChange(val === NONE_OPTION_VALUE ? null : val);
            }}
          >
            <SelectTrigger
              id="stitch-hub-entity"
              aria-label="Select source hub entity"
              className={cn(validationErrors.sourceConnectionEntityId && 'border-destructive')}
            >
              <SelectValue placeholder="Choose a subscribed Hub Entity or Replica stream">
                {selectedHubEntity ? (
                  <span className="inline-flex items-center gap-2 truncate">
                    <ConnectorIcon
                      appId={selectedHubEntity.appId}
                      displayName={selectedHubEntity.connectionName}
                      iconUrl={catalogAppsById.get(selectedHubEntity.appId)?.iconUrl}
                      category={catalogAppsById.get(selectedHubEntity.appId)?.category}
                      size="xs"
                    />
                    <span className="truncate font-medium">{selectedHubEntity.streamName}</span>
                    <span className="text-xs text-muted-foreground">
                      ({selectedHubEntity.connectionName})
                    </span>
                  </span>
                ) : undefined}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {hubEntities.map((entity) => {
                const app = catalogAppsById.get(entity.appId);
                return (
                  <SelectItem key={entity.entityId} value={entity.entityId}>
                    <span className="inline-flex items-center gap-2">
                      <ConnectorIcon
                        appId={entity.appId}
                        displayName={entity.connectionName}
                        iconUrl={app?.iconUrl}
                        category={app?.category}
                        size="xs"
                      />
                      <span className="font-medium">{entity.streamName}</span>
                      <span className="text-xs text-muted-foreground">
                        · {entity.connectionName}
                      </span>
                      <Badge
                        variant={entity.isCanonical ? 'secondary' : 'outline'}
                        className="text-[10px]"
                      >
                        {entity.isCanonical ? 'Canonical' : 'Replica Stream'}
                      </Badge>
                    </span>
                  </SelectItem>
                );
              })}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">
            Choose which subscribed Hub Entity or Replica stream triggers this Stitch.
          </p>
          {validationErrors.sourceConnectionEntityId ? (
            <p className="text-xs text-destructive">{validationErrors.sourceConnectionEntityId}</p>
          ) : null}
        </div>
      ) : null}

      {blueprint.connectionSlots.length > 0 ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {blueprint.connectionSlots.map((slot) => {
            const eligible = connections.filter((conn) =>
              isConnectionEligibleForSlot(conn, slot, catalogAppsById.get(conn.appId)),
            );
            const selectedIds = bindings[slot.key] ?? [];
            const slotError = validationErrors[`slot:${slot.key}`];

            if (slot.cardinality === SlotCardinality.MULTIPLE) {
              return (
                <MultiConnectionSlotField
                  key={slot.key}
                  slot={slot}
                  eligibleConnections={eligible}
                  catalogAppsById={catalogAppsById}
                  selectedIds={selectedIds}
                  onChange={(nextIds) => handleSlotChange(slot.key, nextIds)}
                  error={slotError}
                />
              );
            }

            return (
              <SingleConnectionSlotField
                key={slot.key}
                slot={slot}
                eligibleConnections={eligible}
                catalogAppsById={catalogAppsById}
                selectedIds={selectedIds}
                onChange={(nextIds) => handleSlotChange(slot.key, nextIds)}
                error={slotError}
              />
            );
          })}
        </div>
      ) : null}

      {blueprint.supportsMappingSpec ? (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <Label htmlFor="stitch-mapping-spec" className="text-xs font-medium">
              Field Mapping Specification (Optional)
            </Label>
            {onOpenFieldMapper ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={onOpenFieldMapper}
                className="h-6 gap-1 px-2 text-xs text-brand-ink"
              >
                <Sparkles className="h-3 w-3" />
                <span>Open Field Mapper</span>
              </Button>
            ) : null}
          </div>
          <Select
            value={mappingSpecId ?? NONE_OPTION_VALUE}
            onValueChange={(val) => {
              onMappingSpecIdChange(val === NONE_OPTION_VALUE ? null : val);
            }}
          >
            <SelectTrigger id="stitch-mapping-spec" aria-label="Select field mapping specification">
              <SelectValue placeholder="None (Direct Pass-Through)" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE_OPTION_VALUE}>None (Direct Pass-Through)</SelectItem>
              {compatibleMappingSpecs.map((spec) => (
                <SelectItem key={spec.id} value={spec.id}>
                  {spec.name} ({spec.targetEntityName})
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">
            Transform fields and resolve cross-system IDs before delivering to the destination.
          </p>
        </div>
      ) : null}

      {blueprint.configFields.length > 0 ? (
        <div className="space-y-3 rounded-lg border border-border bg-card/50 p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Blueprint Parameters
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {blueprint.configFields.map((field) => (
              <ConfigFieldControl
                key={field.key}
                field={field}
                value={config[field.key]}
                onChange={(nextVal) => handleConfigFieldChange(field.key, nextVal)}
                error={validationErrors[`config:${field.key}`]}
              />
            ))}
          </div>
        </div>
      ) : null}

      {blueprint.supportsFilterCondition ? (
        <ConditionRuleBuilder value={condition} onChange={onConditionChange} />
      ) : null}
    </div>
  );
}
