import {
  type ApiProblem,
  Badge,
  Button,
  cn,
  FormSection,
  Input,
  Label,
  PageHeader,
  Skeleton,
  StatusBadge,
  StatusTone,
  Textarea,
} from '@soopa/ui';
import { CheckCircle2, Layers, Search, Workflow } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { useMappingSpecsQuery } from '../../application/use-mapping-spec-queries';
import {
  useBlueprintsQuery,
  useRegisterStitchMutation,
  useTenantHubEntitiesQuery,
} from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  BlueprintTriggerMode,
  ProcessingLane,
  SlotCardinality,
  StitchStatus,
  type StitchStatusValue,
} from '../../domain/enums';
import {
  type BlueprintSummary,
  formatProcessingLaneLabel,
  resolveDefaultBlueprintConfig,
  type Stitch,
  type StitchCondition,
} from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { sanitizeConditionForWire } from './ConditionRuleBuilder';
import { StitchBindingFields } from './StitchBindingFields';

export interface CreateStitchPageProps {
  readonly onBack?: () => void;
  readonly onCreated?: (stitch: Stitch) => void;
}

function validateBeforeCreate(
  blueprint: BlueprintSummary,
  bindings: Readonly<Record<string, readonly string[]>>,
  sourceConnectionEntityId: string | null,
  config: Readonly<Record<string, unknown>>,
  status: StitchStatusValue,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (
    status === StitchStatus.ACTIVE &&
    blueprint.triggerMode === BlueprintTriggerMode.HUB_ENTITY_PICKER &&
    !sourceConnectionEntityId
  ) {
    errors.sourceConnectionEntityId = 'Select a source Hub Entity before activating.';
  }

  if (status === StitchStatus.ACTIVE) {
    for (const slot of blueprint.connectionSlots) {
      const bound = bindings[slot.key] ?? [];
      if (slot.required && bound.length === 0) {
        errors[`slot:${slot.key}`] = `${slot.label} is required to activate this Stitch.`;
      }
    }
    for (const field of blueprint.configFields) {
      if (!field.required) continue;
      const val = config[field.key];
      if (val === undefined || val === null || String(val).trim() === '') {
        errors[`config:${field.key}`] = `${field.label} is required.`;
      }
    }
  }

  return errors;
}

export function CreateStitchPage({
  onBack,
  onCreated,
}: CreateStitchPageProps = {}): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);

  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<string>('ALL');
  const [selectedBlueprintId, setSelectedBlueprintId] = useState<string>('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [bindings, setBindings] = useState<Record<string, readonly string[]>>({});
  const [sourceConnectionEntityId, setSourceConnectionEntityId] = useState<string | null>(null);
  const [mappingSpecId, setMappingSpecId] = useState<string | null>(null);
  const [condition, setCondition] = useState<StitchCondition | null>(null);
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

  const blueprintsView = useBlueprintsQuery(undefined, canWriteFlows);
  const connectionsView = useConnectionsQuery(undefined, canWriteFlows);
  const catalogAppsById = useCatalogAppLookup(canWriteFlows);
  const hubEntitiesView = useTenantHubEntitiesQuery(undefined, canWriteFlows);
  const mappingSpecsView = useMappingSpecsQuery(undefined, canWriteFlows);
  const registerMutation = useRegisterStitchMutation();

  const blueprints = blueprintsView.data ?? [];
  const connections = connectionsView.data ?? [];
  const hubEntities = hubEntitiesView.data ?? [];
  const mappingSpecs = mappingSpecsView.data ?? [];

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const bp of blueprints) {
      if (bp.category) set.add(bp.category);
    }
    return Array.from(set).sort();
  }, [blueprints]);

  const filteredBlueprints = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return blueprints.filter((bp) => {
      if (categoryFilter !== 'ALL' && bp.category !== categoryFilter) {
        return false;
      }
      if (!q) return true;
      const hay = `${bp.name} ${bp.description} ${bp.category} ${bp.tags.join(' ')}`.toLowerCase();
      return hay.includes(q);
    });
  }, [blueprints, categoryFilter, searchQuery]);

  const selectedBlueprint = useMemo(
    () => blueprints.find((bp) => bp.id === selectedBlueprintId) ?? null,
    [blueprints, selectedBlueprintId],
  );

  const handleSelectBlueprint = (bp: BlueprintSummary): void => {
    setSelectedBlueprintId(bp.id);
    setBindings({});
    setSourceConnectionEntityId(null);
    setMappingSpecId(null);
    setCondition(null);
    setConfig(resolveDefaultBlueprintConfig(bp));
    setValidationErrors({});
    setProblem(null);
  };

  const handleBack = (): void => {
    if (onBack) {
      onBack();
    } else {
      navigation.toStitches();
    }
  };

  const handleSubmit = async (targetStatus: StitchStatusValue): Promise<void> => {
    if (!selectedBlueprint) {
      return;
    }
    setProblem(null);
    const errors = validateBeforeCreate(
      selectedBlueprint,
      bindings,
      sourceConnectionEntityId,
      config,
      targetStatus,
    );
    setValidationErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    const res = await registerMutation.mutateAsync({
      blueprintId: selectedBlueprint.id,
      name: name.trim(),
      description: description.trim(),
      bindings,
      sourceConnectionEntityId,
      mappingSpecId,
      condition: sanitizeConditionForWire(condition),
      config,
      status: targetStatus,
    });

    if (!res.ok) {
      setProblem(res.error);
      return;
    }

    toast.success(
      targetStatus === StitchStatus.DRAFT
        ? `Saved draft Stitch '${res.value.name || selectedBlueprint.name}'.`
        : `Activated Stitch '${res.value.name || selectedBlueprint.name}'.`,
    );
    if (onCreated) {
      onCreated(res.value);
    } else {
      navigation.toStitchDetail(res.value.id);
    }
  };

  if (!canWriteFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Create Stitch"
          backButton={{
            label: 'Stitches',
            onClick: handleBack,
          }}
        />
        <IpAccessRestrictedCard
          title="Stitch Creation Restricted"
          description="Creating or activating Stitches requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Stitches"
          onBack={handleBack}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Create Stitch"
        description="Choose a Workflow Blueprint, bind your tenant connections, and save as a draft or activate immediately."
        backButton={{
          label: 'Stitches',
          onClick: handleBack,
        }}
      />

      <ApiProblemBanner
        problem={
          problem ??
          blueprintsView.problem ??
          connectionsView.problem ??
          hubEntitiesView.problem ??
          mappingSpecsView.problem
        }
        onRetry={() => {
          setProblem(null);
          void blueprintsView.refetch();
          void connectionsView.refetch();
          void hubEntitiesView.refetch();
          void mappingSpecsView.refetch();
        }}
      />

      <FormSection
        title="1. Choose a Blueprint"
        description="Select a code-authored workflow template to activate for your tenant."
      >
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant={categoryFilter === 'ALL' ? 'secondary' : 'ghost'}
              size="sm"
              onClick={() => setCategoryFilter('ALL')}
              className="h-7 px-2.5 text-xs"
            >
              All ({blueprints.length})
            </Button>
            {categories.map((cat) => (
              <Button
                key={cat}
                type="button"
                variant={categoryFilter === cat ? 'secondary' : 'ghost'}
                size="sm"
                onClick={() => setCategoryFilter(cat)}
                className="h-7 px-2.5 text-xs"
              >
                {cat}
              </Button>
            ))}
          </div>

          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search blueprints..."
              aria-label="Search blueprints"
              className="h-8 w-full pl-8 text-xs sm:w-56"
            />
          </div>
        </div>

        {blueprintsView.isLoading ? (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <Skeleton className="h-32 w-full rounded-xl" />
            <Skeleton className="h-32 w-full rounded-xl" />
          </div>
        ) : filteredBlueprints.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border p-8 text-center text-xs text-muted-foreground">
            No workflow blueprints match your search criteria.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {filteredBlueprints.map((bp) => {
              const isSelected = bp.id === selectedBlueprintId;
              const isBatchLane = bp.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR;
              return (
                <button
                  key={bp.id}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => handleSelectBlueprint(bp)}
                  className={cn(
                    'flex flex-col justify-between gap-3 rounded-xl border p-4 text-left transition-all hover:border-primary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    isSelected
                      ? 'border-primary bg-primary/5 ring-1 ring-primary/30'
                      : 'border-border bg-card',
                  )}
                >
                  <div className="space-y-1.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-primary/20 bg-primary/10 text-brand-ink">
                          {isBatchLane ? (
                            <Layers className="h-3.5 w-3.5" />
                          ) : (
                            <Workflow className="h-3.5 w-3.5" />
                          )}
                        </div>
                        <span className="text-sm font-semibold text-foreground">{bp.name}</span>
                      </div>
                      {isSelected ? (
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-brand-ink" />
                      ) : null}
                    </div>
                    <p className="text-xs leading-relaxed text-muted-foreground">
                      {bp.description}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 pt-1">
                    <StatusBadge
                      label={formatProcessingLaneLabel(bp.processingLane)}
                      tone={isBatchLane ? StatusTone.REPLAY : StatusTone.HEALTHY}
                    />
                    <Badge variant="outline" className="text-[10px] font-normal">
                      {bp.category}
                    </Badge>
                    {bp.connectionSlots.map((slot) => (
                      <Badge key={slot.key} variant="secondary" className="text-[10px] font-normal">
                        {slot.label}
                        {slot.cardinality === SlotCardinality.MULTIPLE ? ' (Multi)' : ''}
                      </Badge>
                    ))}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </FormSection>

      {selectedBlueprint ? (
        <>
          <FormSection
            title="2. Bind Connections & Configure"
            description={`Configure tenant connections and parameters for "${selectedBlueprint.name}".`}
          >
            <StitchBindingFields
              blueprint={selectedBlueprint}
              connections={connections}
              catalogAppsById={catalogAppsById}
              hubEntities={hubEntities}
              mappingSpecs={mappingSpecs}
              bindings={bindings}
              onBindingsChange={setBindings}
              sourceConnectionEntityId={sourceConnectionEntityId}
              onSourceConnectionEntityIdChange={setSourceConnectionEntityId}
              mappingSpecId={mappingSpecId}
              onMappingSpecIdChange={setMappingSpecId}
              condition={condition}
              onConditionChange={setCondition}
              config={config}
              onConfigChange={setConfig}
              onOpenFieldMapper={
                navigation.toStitchMapper ? () => navigation.toStitchMapper?.() : undefined
              }
              validationErrors={validationErrors}
            />
          </FormSection>

          <FormSection
            title="3. Name & Launch"
            description="Give this Stitch a clear operational name, then save as a draft or activate it immediately."
            footer={
              <>
                <Button type="button" variant="outline" size="sm" onClick={handleBack}>
                  Cancel
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={registerMutation.isPending}
                  onClick={() => void handleSubmit(StitchStatus.DRAFT)}
                >
                  {registerMutation.isPending ? 'Saving...' : 'Save as Draft'}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={registerMutation.isPending}
                  onClick={() => void handleSubmit(StitchStatus.ACTIVE)}
                >
                  {registerMutation.isPending ? 'Creating...' : 'Create & Activate'}
                </Button>
              </>
            }
          >
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="stitch-name" className="text-xs font-medium">
                  Stitch Name
                </Label>
                <Input
                  id="stitch-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={`e.g. ${selectedBlueprint.name}`}
                />
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="stitch-description" className="text-xs font-medium">
                  Description
                </Label>
                <Textarea
                  id="stitch-description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Operational purpose, SLA, and routing notes..."
                  className="resize-none"
                  rows={2}
                />
              </div>
            </div>
          </FormSection>
        </>
      ) : null}
    </div>
  );
}
