import {
  type ApiProblem,
  Badge,
  Button,
  CopyableIdPill,
  FormSection,
  Input,
  Label,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  StatusBadge,
  StatusTone,
  Textarea,
} from '@soopa/ui';
import React, { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { useMappingSpecsQuery } from '../../application/use-mapping-spec-queries';
import {
  useBlueprintQuery,
  useStitchQuery,
  useTenantHubEntitiesQuery,
  useUpdateStitchMutation,
} from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  BlueprintTriggerMode,
  ProcessingLane,
  StitchStatus,
  type StitchStatusValue,
} from '../../domain/enums';
import {
  type BlueprintSummary,
  formatProcessingLaneLabel,
  type Stitch,
  type StitchCondition,
} from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { mapStitchStatusTone } from '../shared/status-mapping';
import { sanitizeConditionForWire } from './ConditionRuleBuilder';
import { StitchBindingFields } from './StitchBindingFields';

export interface EditStitchPageProps {
  readonly stitchId?: string;
  readonly initialStitch?: Stitch | null;
  readonly onBack?: () => void;
  readonly onSaved?: (stitch: Stitch) => void;
}

function validateBeforeSave(
  blueprint: BlueprintSummary | undefined,
  bindings: Readonly<Record<string, readonly string[]>>,
  sourceConnectionEntityId: string | null,
  config: Readonly<Record<string, unknown>>,
  status: StitchStatusValue,
): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!blueprint || status !== StitchStatus.ACTIVE) {
    return errors;
  }
  if (
    blueprint.triggerMode === BlueprintTriggerMode.HUB_ENTITY_PICKER &&
    !sourceConnectionEntityId
  ) {
    errors.sourceConnectionEntityId = 'Select a source Hub Entity before activating.';
  }
  for (const slot of blueprint.connectionSlots) {
    const bound = bindings[slot.key] ?? [];
    if (slot.required && bound.length === 0) {
      errors[`slot:${slot.key}`] = `${slot.label} is required while this Stitch is active.`;
    }
  }
  for (const field of blueprint.configFields) {
    if (!field.required) continue;
    const val = config[field.key];
    if (val === undefined || val === null || String(val).trim() === '') {
      errors[`config:${field.key}`] = `${field.label} is required.`;
    }
  }
  return errors;
}

export function EditStitchPage({
  stitchId = '',
  initialStitch = null,
  onBack,
  onSaved,
}: EditStitchPageProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

  const stitchView = useStitchQuery(stitchId, canWriteFlows && !initialStitch && Boolean(stitchId));
  const stitch = initialStitch ?? stitchView.data ?? null;

  const blueprintView = useBlueprintQuery(
    stitch?.blueprintId ?? '',
    canWriteFlows && Boolean(stitch?.blueprintId),
  );
  const connectionsView = useConnectionsQuery(undefined, canWriteFlows);
  const catalogAppsById = useCatalogAppLookup(canWriteFlows);
  const hubEntitiesView = useTenantHubEntitiesQuery(undefined, canWriteFlows);
  const mappingSpecsView = useMappingSpecsQuery(undefined, canWriteFlows);
  const updateMutation = useUpdateStitchMutation();

  const blueprint = blueprintView.data;
  const connections = connectionsView.data ?? [];
  const hubEntities = hubEntitiesView.data ?? [];
  const mappingSpecs = mappingSpecsView.data ?? [];

  const hydratedStitchIdRef = useRef<string | null>(stitch?.id ?? null);
  const [name, setName] = useState(stitch?.name ?? '');
  const [description, setDescription] = useState(stitch?.description ?? '');
  const [status, setStatus] = useState<StitchStatusValue>(stitch?.status ?? StitchStatus.ACTIVE);
  const [bindings, setBindings] = useState<Record<string, readonly string[]>>(() => ({
    ...stitch?.bindings,
  }));
  const [sourceConnectionEntityId, setSourceConnectionEntityId] = useState<string | null>(
    stitch?.sourceConnectionEntityId ?? null,
  );
  const [mappingSpecId, setMappingSpecId] = useState<string | null>(stitch?.mappingSpecId ?? null);
  const [condition, setCondition] = useState<StitchCondition | null>(stitch?.condition ?? null);
  const [config, setConfig] = useState<Record<string, unknown>>(() => ({
    ...stitch?.config,
  }));

  useEffect(() => {
    if (stitch && hydratedStitchIdRef.current !== stitch.id) {
      hydratedStitchIdRef.current = stitch.id;
      setName(stitch.name ?? '');
      setDescription(stitch.description ?? '');
      setStatus(stitch.status);
      setBindings({ ...stitch.bindings });
      setSourceConnectionEntityId(stitch.sourceConnectionEntityId);
      setMappingSpecId(stitch.mappingSpecId);
      setCondition(stitch.condition ?? null);
      setConfig({ ...stitch.config });
    }
  }, [stitch]);

  const handleBack = (): void => {
    if (onBack) {
      onBack();
    } else if (stitch) {
      navigation.toStitchDetail(stitch.id);
    } else {
      navigation.toStitches();
    }
  };

  if (!canWriteFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Edit Stitch"
          backButton={{
            label: 'Stitches',
            onClick: handleBack,
          }}
        />
        <IpAccessRestrictedCard
          title="Stitch Modification Restricted"
          description="Editing Stitch configuration requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Stitches"
          onBack={handleBack}
        />
      </div>
    );
  }

  const handleSave = async (event: React.FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (!stitch) return;
    setProblem(null);

    const errors = validateBeforeSave(
      blueprint,
      bindings,
      sourceConnectionEntityId,
      config,
      status,
    );
    setValidationErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    const res = await updateMutation.mutateAsync({
      stitchId: stitch.id,
      input: {
        name: name.trim(),
        description: description.trim(),
        bindings,
        sourceConnectionEntityId,
        mappingSpecId,
        condition: sanitizeConditionForWire(condition),
        config,
        status,
      },
    });

    if (!res.ok) {
      setProblem(res.error);
      return;
    }

    toast.success(`Updated Stitch '${res.value.name || blueprint?.name || res.value.id}'.`);
    if (onSaved) {
      onSaved(res.value);
    } else {
      navigation.toStitchDetail(res.value.id);
    }
  };

  const isLoading =
    (!stitch && stitchView.isLoading) || (Boolean(stitch) && blueprintView.isLoading);

  return (
    <div className="space-y-6">
      <PageHeader
        title={stitch ? `Edit "${stitch.name || blueprint?.name || stitch.id}"` : 'Edit Stitch'}
        description="Update connection bindings, source entity, field mapping, filter rules, parameters, and lifecycle status."
        backButton={{
          label: stitch ? 'Stitch Detail' : 'Stitches',
          onClick: handleBack,
        }}
      />

      <ApiProblemBanner
        problem={
          problem ??
          stitchView.problem ??
          blueprintView.problem ??
          connectionsView.problem ??
          hubEntitiesView.problem ??
          mappingSpecsView.problem
        }
        onRetry={() => {
          setProblem(null);
          if (!initialStitch && stitchId) void stitchView.refetch();
          if (stitch?.blueprintId) void blueprintView.refetch();
          void connectionsView.refetch();
          void hubEntitiesView.refetch();
          void mappingSpecsView.refetch();
        }}
      />

      {isLoading ? (
        <Skeleton className="h-72 w-full rounded-xl" />
      ) : !stitch ? (
        <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Stitch <span className="font-mono text-foreground">{stitchId}</span> was not found.
        </div>
      ) : (
        <form onSubmit={(e) => void handleSave(e)} className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/30 px-4 py-3 text-xs">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-muted-foreground">Blueprint:</span>
                <span className="font-semibold text-foreground">
                  {blueprint?.name ?? 'Workflow Blueprint'}
                </span>
                {blueprint ? (
                  <>
                    <StatusBadge
                      label={formatProcessingLaneLabel(blueprint.processingLane)}
                      tone={
                        blueprint.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR
                          ? StatusTone.REPLAY
                          : StatusTone.HEALTHY
                      }
                    />
                    <Badge variant="outline" className="text-[10px]">
                      {blueprint.category}
                    </Badge>
                  </>
                ) : null}
              </div>
              <p className="text-muted-foreground">
                The Blueprint cannot be changed after creation. Create a new Stitch to switch
                Blueprints.
              </p>
            </div>
            <CopyableIdPill value={stitch.id} prefixLabel="Stitch" />
          </div>

          {blueprint ? (
            <FormSection
              title="Bindings & Configuration"
              description="Adjust bound tenant connections, mapping specifications, parameters, and routing filters."
            >
              <StitchBindingFields
                blueprint={blueprint}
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
          ) : null}

          <FormSection
            title="Details & Lifecycle Status"
            description="Update operational metadata and control whether this Stitch processes live events."
            footer={
              <>
                <Button type="button" variant="outline" size="sm" onClick={handleBack}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? 'Saving...' : 'Save Changes'}
                </Button>
              </>
            }
          >
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="edit-stitch-name" className="text-xs font-medium">
                  Stitch Name
                </Label>
                <Input
                  id="edit-stitch-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Outbound Record Sync"
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="edit-stitch-status" className="text-xs font-medium">
                  Lifecycle Status
                </Label>
                <Select
                  value={status}
                  onValueChange={(val) => {
                    if (
                      val === StitchStatus.DRAFT ||
                      val === StitchStatus.ACTIVE ||
                      val === StitchStatus.PAUSED
                    ) {
                      setStatus(val);
                    }
                  }}
                >
                  <SelectTrigger id="edit-stitch-status" aria-label="Select Stitch status">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {stitch.status === StitchStatus.DRAFT ? (
                      <SelectItem value={StitchStatus.DRAFT}>Draft</SelectItem>
                    ) : null}
                    <SelectItem value={StitchStatus.ACTIVE}>Active</SelectItem>
                    <SelectItem value={StitchStatus.PAUSED}>Paused</SelectItem>
                  </SelectContent>
                </Select>
                <div className="pt-0.5">
                  <StatusBadge label={status} tone={mapStitchStatusTone(status)} />
                </div>
              </div>

              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="edit-stitch-description" className="text-xs font-medium">
                  Description
                </Label>
                <Textarea
                  id="edit-stitch-description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Operational purpose, SLA, and routing notes..."
                  className="resize-none"
                  rows={2}
                />
              </div>
            </div>
          </FormSection>
        </form>
      )}
    </div>
  );
}
