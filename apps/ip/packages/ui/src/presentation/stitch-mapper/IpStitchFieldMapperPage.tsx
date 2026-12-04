import {
  ApiErrorCode,
  type ApiProblem,
  Button,
  Card,
  CardContent,
  CopyableIdPill,
  PageHeader,
} from '@soopa/ui';
import { CheckCircle2, Sparkles, Workflow, Zap } from 'lucide-react';
import React, { useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import {
  useAddConnectionEntityMutation,
  useConnectionEntitiesQuery,
} from '../../application/use-connection-entity-queries';
import {
  useConnectionsQuery,
  useDiscoveredStreamsQuery,
} from '../../application/use-connection-queries';
import {
  usePreviewMappingSpecMutation,
  useSaveMappingSpecMutation,
} from '../../application/use-mapping-spec-queries';
import { useHandlersQuery, useRegisterStitchMutation } from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  applyFieldMappings,
  autoMapFields,
  type FieldMappingRule,
  inferSchemaFromSampleJson,
  MappingRuleType,
  type TargetSchemaField,
} from '../../domain/field-mapping';
import { type MappingSpecRule, type PreviewMappingSpecResult } from '../../domain/mapping-spec';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { IpEmptyStateIllustration } from '../shared/IpEmptyStateIllustration';
import { DestinationSchemaSheet } from './DestinationSchemaSheet';
import { MapperLivePreviewCard } from './MapperLivePreviewCard';
import { MapperPipelineConfigCard } from './MapperPipelineConfigCard';
import { MapperWorkspaceTabs } from './MapperWorkspaceTabs';
import {
  BUILT_IN_MAPPED_DELIVERY_WORKFLOW_ID,
  buildCanonicalModelFromEntityFields,
  buildTargetFieldsFromEntityFields,
  CUSTOM_SCHEMA_SENTINEL,
  isRuleEffectivelyMapped,
} from './mapper-constants';

export interface IpStitchFieldMapperPageProps {
  readonly initialSourceConnectionId?: string;
  readonly initialStreamName?: string;
  readonly initialTargetConnectionId?: string;
  readonly initialTargetTopic?: string;
}

export function IpStitchFieldMapperPage({
  initialSourceConnectionId,
  initialStreamName,
  initialTargetConnectionId,
  initialTargetTopic,
}: IpStitchFieldMapperPageProps) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canQueryFlowMetadata = canWriteFlows && canReadFlows;
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [schemaSheetProblem, setSchemaSheetProblem] = useState<ApiProblem | null>(null);

  const connectionsView = useConnectionsQuery(undefined, canQueryFlowMetadata);
  const catalogAppsById = useCatalogAppLookup(canQueryFlowMetadata);
  const handlersView = useHandlersQuery(canQueryFlowMetadata);
  const registerStitchMutation = useRegisterStitchMutation();
  const saveMappingSpecMutation = useSaveMappingSpecMutation();
  const previewMappingSpecMutation = usePreviewMappingSpecMutation();
  const previewRequestSeqRef = useRef<number>(0);
  const [serverPreviewResult, setServerPreviewResult] = useState<PreviewMappingSpecResult | null>(
    null,
  );
  const [gemSampleOverrides, setGemSampleOverrides] = useState<Record<string, string>>({});

  const [sourceConnectionId, setSourceConnectionId] = useState<string>(
    initialSourceConnectionId ?? '',
  );
  const [prevInitialSourceConn, setPrevInitialSourceConn] = useState(initialSourceConnectionId);
  const [streamName, setStreamName] = useState<string>(initialStreamName ?? '');
  const [prevInitialStream, setPrevInitialStream] = useState(initialStreamName);

  const [targetConnectionId, setTargetConnectionId] = useState<string>(
    initialTargetConnectionId ?? '',
  );
  const [prevInitialTargetConn, setPrevInitialTargetConn] = useState(initialTargetConnectionId);
  const [targetTopic, setTargetTopic] = useState<string>(initialTargetTopic ?? '');
  const [prevInitialTargetTopic, setPrevInitialTargetTopic] = useState(initialTargetTopic);

  const [customContractJson, setCustomContractJson] = useState<string>('');
  const [customTargetFields, setCustomTargetFields] = useState<readonly TargetSchemaField[] | null>(
    null,
  );
  const [schemaModalOpen, setSchemaModalOpen] = useState<boolean>(false);
  const [pendingCustomTopic, setPendingCustomTopic] = useState<string>('');

  const [stitchName, setStitchName] = useState<string>('');
  const [isNameManuallyEdited, setIsNameManuallyEdited] = useState<boolean>(false);
  const [mappingRules, setMappingRules] = useState<readonly FieldMappingRule[]>([]);
  const [isDeployingPipeline, setIsDeployingPipeline] = useState<boolean>(false);
  const [deployedStitchId, setDeployedStitchId] = useState<string | null>(null);
  const [deployedMappingSpecId, setDeployedMappingSpecId] = useState<string | null>(null);

  if (initialSourceConnectionId !== prevInitialSourceConn) {
    setPrevInitialSourceConn(initialSourceConnectionId);
    setSourceConnectionId(initialSourceConnectionId ?? '');
    setMappingRules([]);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    setServerPreviewResult(null);
    setGemSampleOverrides({});
  }
  if (initialStreamName !== prevInitialStream) {
    setPrevInitialStream(initialStreamName);
    setStreamName(initialStreamName ?? '');
    setMappingRules([]);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    setServerPreviewResult(null);
    setGemSampleOverrides({});
  }
  if (initialTargetConnectionId !== prevInitialTargetConn) {
    setPrevInitialTargetConn(initialTargetConnectionId);
    setTargetConnectionId(initialTargetConnectionId ?? '');
    setCustomTargetFields(null);
    setMappingRules([]);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    setServerPreviewResult(null);
    setGemSampleOverrides({});
  }
  if (initialTargetTopic !== prevInitialTargetTopic) {
    setPrevInitialTargetTopic(initialTargetTopic);
    setTargetTopic(initialTargetTopic ?? '');
    setCustomTargetFields(null);
    setMappingRules([]);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    setServerPreviewResult(null);
    setGemSampleOverrides({});
  }

  React.useEffect(() => {
    previewRequestSeqRef.current += 1;
  }, [sourceConnectionId, streamName, targetConnectionId, targetTopic]);

  const invalidatePreviewState = (): void => {
    previewRequestSeqRef.current += 1;
    setServerPreviewResult(null);
  };

  const resetMappingDraft = (): void => {
    previewRequestSeqRef.current += 1;
    setMappingRules([]);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    setServerPreviewResult(null);
    setGemSampleOverrides({});
  };

  const addConnectionEntityMutation = useAddConnectionEntityMutation(targetConnectionId);

  React.useEffect(() => {
    if (!isNameManuallyEdited && streamName && targetTopic) {
      const cleanStream = streamName
        .replace(/[._-]+/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());
      const cleanTopic = targetTopic === CUSTOM_SCHEMA_SENTINEL ? 'Custom Target' : targetTopic;
      setStitchName(`${cleanStream} ➔ ${cleanTopic} Wire Stitch`);
    }
  }, [streamName, targetTopic, isNameManuallyEdited]);

  const handleStitchNameChange = (val: string) => {
    setStitchName(val);
    setIsNameManuallyEdited(true);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
  };

  const sourceEntitiesView = useConnectionEntitiesQuery(sourceConnectionId, canQueryFlowMetadata);
  const sourceDiscoveredView = useDiscoveredStreamsQuery(sourceConnectionId);
  const targetEntitiesView = useConnectionEntitiesQuery(targetConnectionId, canQueryFlowMetadata);
  const targetDiscoveredView = useDiscoveredStreamsQuery(targetConnectionId);

  const availableEntities = useMemo<
    readonly { streamName: string; label: string; canonicalName: string }[]
  >(() => {
    if (!sourceConnectionId) return [];
    const list = new Map<string, { streamName: string; label: string; canonicalName: string }>();

    for (const e of sourceEntitiesView.data ?? []) {
      const canonicalName = e.canonicalEntityType?.trim() || e.streamName.trim().toUpperCase();
      list.set(e.streamName, {
        streamName: e.streamName,
        label: e.canonicalEntityType ? `${e.streamName} (${canonicalName})` : e.streamName,
        canonicalName,
      });
    }

    for (const s of sourceDiscoveredView.data?.streams ?? []) {
      if (!list.has(s.name)) {
        const canonicalName = s.canonicalEntityType?.trim() || s.name.trim().toUpperCase();
        list.set(s.name, {
          streamName: s.name,
          label: s.canonicalEntityType ? `${s.name} (${canonicalName})` : s.name,
          canonicalName,
        });
      }
    }

    if (initialStreamName && !list.has(initialStreamName)) {
      list.set(initialStreamName, {
        streamName: initialStreamName,
        label: initialStreamName,
        canonicalName: initialStreamName.trim().toUpperCase(),
      });
    }

    return Array.from(list.values());
  }, [sourceConnectionId, sourceEntitiesView.data, sourceDiscoveredView.data, initialStreamName]);

  const availableDestinationEntities = useMemo<readonly { value: string; label: string }[]>(() => {
    if (!targetConnectionId) return [];
    const map = new Map<string, string>();
    for (const e of targetEntitiesView.data ?? []) {
      map.set(e.streamName, e.streamName);
    }
    for (const s of targetDiscoveredView.data?.streams ?? []) {
      if (!map.has(s.name)) {
        map.set(s.name, s.name);
      }
    }
    if (targetTopic && !map.has(targetTopic) && targetTopic !== CUSTOM_SCHEMA_SENTINEL) {
      map.set(targetTopic, targetTopic);
    }
    return Array.from(map.entries()).map(([value, label]) => ({ value, label }));
  }, [targetConnectionId, targetEntitiesView.data, targetDiscoveredView.data, targetTopic]);

  const selectedSourceConnection = useMemo(
    () => connectionsView.data?.find((c) => c.id === sourceConnectionId),
    [connectionsView.data, sourceConnectionId],
  );
  const selectedTargetConnection = useMemo(
    () => connectionsView.data?.find((c) => c.id === targetConnectionId),
    [connectionsView.data, targetConnectionId],
  );
  const selectedEntity = useMemo(
    () => availableEntities.find((e) => e.streamName === streamName),
    [availableEntities, streamName],
  );

  const targetFields = useMemo<readonly TargetSchemaField[]>(() => {
    if (customTargetFields !== null) return customTargetFields;
    if (!targetTopic || targetTopic === CUSTOM_SCHEMA_SENTINEL) return [];
    const destEntity = targetEntitiesView.data?.find((e) => e.streamName === targetTopic);
    const destDiscovered = targetDiscoveredView.data?.streams.find((s) => s.name === targetTopic);
    return buildTargetFieldsFromEntityFields(destEntity?.fields ?? destDiscovered?.fields ?? []);
  }, [customTargetFields, targetTopic, targetEntitiesView.data, targetDiscoveredView.data]);

  const activeCanonicalModel = useMemo(() => {
    if (!streamName) return null;
    const entity = sourceEntitiesView.data?.find((e) => e.streamName === streamName);
    const discovered = sourceDiscoveredView.data?.streams.find((s) => s.name === streamName);
    return buildCanonicalModelFromEntityFields(
      streamName,
      entity?.fields ?? discovered?.fields ?? [],
      entity?.canonicalEntityType ?? discovered?.canonicalEntityType ?? null,
      entity?.primaryKey ?? discovered?.primaryKey ?? null,
    );
  }, [sourceEntitiesView.data, sourceDiscoveredView.data, streamName]);

  const handleApplyTargetFields = (fields: readonly TargetSchemaField[]) => {
    setCustomTargetFields(fields);
    resetMappingDraft();
    setSchemaModalOpen(false);
    toast.success(`Applied ${fields.length} target fields to mapping.`);
  };

  const handleClearCustomContract = () => {
    setCustomContractJson('');
    setCustomTargetFields([]);
    resetMappingDraft();
    toast.success('Cleared custom schema.');
  };

  const handleAutoMapClick = () => {
    if (!activeCanonicalModel) return;
    const srcFieldNames = activeCanonicalModel.fields.map((f) => f.name);
    const autoRules = autoMapFields(srcFieldNames, targetFields);
    setMappingRules(autoRules);
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    invalidatePreviewState();
    const mapped = autoRules.filter(isRuleEffectivelyMapped).length;
    toast.success(`Auto-mapped ${mapped} of ${targetFields.length} target fields.`);
  };

  const updateMappingRule = (targetField: string, patch: Partial<FieldMappingRule>) => {
    setDeployedMappingSpecId(null);
    setDeployedStitchId(null);
    invalidatePreviewState();
    setMappingRules((prev) => {
      const exists = prev.some((r) => r.targetField === targetField);
      if (exists) {
        return prev.map((r) => (r.targetField === targetField ? { ...r, ...patch } : r));
      }
      return [
        ...prev,
        {
          targetField,
          ruleType: MappingRuleType.DIRECT,
          ...patch,
        },
      ];
    });
  };

  const liveProjectedOutput = useMemo<Record<string, unknown>>(() => {
    if (serverPreviewResult) return serverPreviewResult.projectedPayload;
    if (!activeCanonicalModel) return {};
    return applyFieldMappings(activeCanonicalModel.defaultSampleRecord, mappingRules);
  }, [activeCanonicalModel, mappingRules, serverPreviewResult]);

  const toSpecRules = (rules: readonly FieldMappingRule[]): MappingSpecRule[] =>
    rules.map((r) => ({
      targetField: r.targetField,
      ruleType: r.ruleType,
      sourceField:
        r.ruleType === MappingRuleType.DIRECT || r.ruleType === MappingRuleType.GEM_LOOKUP
          ? (r.sourceField ?? null)
          : null,
      constantValue: r.ruleType === MappingRuleType.CONSTANT ? (r.constantValue ?? null) : null,
      gemEntityDomain:
        r.ruleType === MappingRuleType.GEM_LOOKUP ? (r.gemEntityDomain ?? null) : null,
    }));

  const findIncompleteGemRule = (
    rules: readonly FieldMappingRule[],
  ): FieldMappingRule | undefined =>
    rules.find(
      (r) =>
        r.ruleType === MappingRuleType.GEM_LOOKUP &&
        (!r.sourceField?.trim() || !r.gemEntityDomain?.trim()),
    );

  const handleServerPreviewClick = async () => {
    if (!activeCanonicalModel) return;
    const incompleteGemRule = findIncompleteGemRule(mappingRules);
    if (incompleteGemRule) {
      const validationProblem: ApiProblem = {
        code: ApiErrorCode.VALIDATION_ERROR,
        status: 422,
        message: `GEM Lookup rule for "${incompleteGemRule.targetField}" requires both a Source Field and a GEM Entity Domain.`,
      };
      setProblem(validationProblem);
      toast.error(validationProblem.message);
      return;
    }
    setProblem(null);
    const cleanedOverrides: Record<string, string> = {};
    for (const [key, value] of Object.entries(gemSampleOverrides)) {
      const trimmed = value.trim();
      if (trimmed) {
        cleanedOverrides[key] = trimmed;
      }
    }
    const requestSeq = ++previewRequestSeqRef.current;
    const res = await previewMappingSpecMutation.mutateAsync({
      rules: toSpecRules(mappingRules),
      samplePayload: activeCanonicalModel.defaultSampleRecord,
      gemSampleOverrides: cleanedOverrides,
      sourceConnectionId: sourceConnectionId || null,
      targetConnectionId: targetConnectionId || null,
    });
    if (requestSeq !== previewRequestSeqRef.current) {
      return;
    }
    if (!res.ok) {
      setProblem(res.error);
      toast.error(res.error.message || 'Mapping preview failed.');
      return;
    }
    setServerPreviewResult(res.value);
    if (res.value.unresolvedGemFields.length > 0) {
      toast.warning(
        `Preview completed with ${res.value.unresolvedGemFields.length} unresolved GEM lookup field(s).`,
      );
      return;
    }
    toast.success('Verified wire projection with backend preview.');
  };

  const mappedCount = useMemo(
    () => mappingRules.filter(isRuleEffectivelyMapped).length,
    [mappingRules],
  );

  const requiredUnmappedCount = useMemo(
    () =>
      targetFields.filter((t) => {
        if (!t.required) return false;
        const rule = mappingRules.find((r) => r.targetField === t.name);
        return !isRuleEffectivelyMapped(rule);
      }).length,
    [targetFields, mappingRules],
  );

  const isSourceSelected = Boolean(sourceConnectionId && streamName && activeCanonicalModel);
  const isDestinationSelected = Boolean(targetConnectionId && targetTopic.trim());
  const isPipelineConfigured = isSourceSelected && isDestinationSelected;
  const isReadyToDeploy = isPipelineConfigured && requiredUnmappedCount === 0;
  const isDeploying =
    isDeployingPipeline || saveMappingSpecMutation.isPending || registerStitchMutation.isPending;

  const handleDeployStitch = async () => {
    if (
      isDeployingPipeline ||
      !activeCanonicalModel ||
      !targetConnectionId ||
      !targetTopic.trim()
    ) {
      return;
    }

    const incompleteGemRule = findIncompleteGemRule(mappingRules);
    if (incompleteGemRule) {
      const validationProblem: ApiProblem = {
        code: ApiErrorCode.VALIDATION_ERROR,
        status: 422,
        message: `GEM Lookup rule for "${incompleteGemRule.targetField}" requires both a Source Field and a GEM Entity Domain.`,
      };
      setProblem(validationProblem);
      toast.error(validationProblem.message);
      return;
    }

    setIsDeployingPipeline(true);
    setProblem(null);

    try {
      const workflowId =
        activeCanonicalModel.targetWorkflowId ||
        handlersView.data?.[0]?.id ||
        BUILT_IN_MAPPED_DELIVERY_WORKFLOW_ID;
      const effectiveName = stitchName.trim() || `${streamName} ➔ ${targetTopic} Wire Stitch`;

      let mappingSpecId = deployedMappingSpecId;
      if (!mappingSpecId) {
        const specRules = toSpecRules(mappingRules);

        const specRes = await saveMappingSpecMutation.mutateAsync({
          name: `${effectiveName} Field Mapping`,
          description: `Declarative translation rules from ${activeCanonicalModel.canonicalEventType} to ${targetTopic}`,
          sourceType: activeCanonicalModel.canonicalEventType,
          targetConnectionId,
          targetEntityName: targetTopic,
          rules: specRules,
          isActive: true,
        });

        if (!specRes.ok) {
          setProblem(specRes.error);
          toast.error(specRes.error.message || 'Failed to persist field mapping specification.');
          return;
        }
        mappingSpecId = specRes.value.id;
        setDeployedMappingSpecId(mappingSpecId);
      }

      const res = await registerStitchMutation.mutateAsync({
        name: effectiveName,
        targetConnectionId: targetConnectionId || null,
        mappingSpecId,
        workflowId,
        canonicalEventType: activeCanonicalModel.canonicalEventType,
        idempotencyKeyField: activeCanonicalModel.idempotencyKeyField || 'event_id',
        concurrencyKeyField: activeCanonicalModel.concurrencyKeyField ?? null,
        isActive: true,
      });

      if (!res.ok) {
        setProblem(res.error);
        toast.error(res.error.message || 'Failed to deploy Stitch pipeline.');
        return;
      }

      setDeployedStitchId(res.value.id);
      toast.success(
        `Stitch pipeline deployed & activated successfully! (Stitch: ${res.value.id}, Spec: ${mappingSpecId})`,
      );
    } catch (caught) {
      const unexpectedProblem: ApiProblem = {
        code: ApiErrorCode.SERVER_ERROR,
        status: 500,
        message:
          caught instanceof Error ? caught.message : 'Unexpected error deploying Stitch pipeline.',
      };
      setProblem(unexpectedProblem);
      toast.error(unexpectedProblem.message);
    } finally {
      setIsDeployingPipeline(false);
    }
  };

  if (!canWriteFlows) {
    return (
      <div className="space-y-5">
        <PageHeader
          title="Stitch & Field Mapper"
          backButton={{
            label: 'Back to Stitches',
            onClick: () => navigation.toStitches(),
          }}
        />
        <IpAccessRestrictedCard
          title="Field Mapper Restricted"
          description="Authoring declarative field mapping specifications and deploying Stitches requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Stitches"
          onBack={() => navigation.toStitches()}
        />
      </div>
    );
  }

  const pageProblem =
    problem ??
    connectionsView.problem ??
    handlersView.problem ??
    sourceEntitiesView.problem ??
    targetEntitiesView.problem;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Stitch & Field Mapper"
        backButton={{
          label: 'Back to Stitches',
          onClick: () => navigation.toStitches(),
        }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={
                !canReadFlows || !isPipelineConfigured || previewMappingSpecMutation.isPending
              }
              onClick={() => void handleServerPreviewClick()}
              className="gap-1.5"
            >
              <span>{previewMappingSpecMutation.isPending ? 'Previewing...' : 'Test Preview'}</span>
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!isPipelineConfigured}
              onClick={handleAutoMapClick}
              className="gap-1.5 text-brand-ink"
            >
              <Sparkles className="h-4 w-4" />
              <span>Auto-Map</span>
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!isReadyToDeploy || isDeploying}
              onClick={() => void handleDeployStitch()}
              className="gap-1.5 bg-primary text-primary-foreground font-semibold"
            >
              <Zap className="h-4 w-4" />
              <span>{isDeploying ? 'Deploying...' : 'Deploy & Activate Stitch'}</span>
            </Button>
          </div>
        }
      />

      <ApiProblemBanner
        problem={pageProblem}
        onRetry={() => {
          setProblem(null);
          void connectionsView.refetch();
          void handlersView.refetch();
          if (sourceConnectionId) void sourceEntitiesView.refetch();
          if (targetConnectionId) void targetEntitiesView.refetch();
        }}
      />

      {deployedStitchId ? (
        <Card className="border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)]">
          <CardContent className="py-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <CheckCircle2 className="h-5 w-5 text-[var(--status-healthy-fg)] shrink-0" />
                <div>
                  <h4 className="font-semibold text-sm text-foreground">
                    {stitchName.trim() || 'Stitch Pipeline Deployed & Active'}
                  </h4>
                  <span className="text-xs text-muted-foreground font-mono">
                    {streamName} ──▶ {targetTopic}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <CopyableIdPill value={deployedStitchId} prefixLabel="Stitch ID" />
                {deployedMappingSpecId ? (
                  <CopyableIdPill value={deployedMappingSpecId} prefixLabel="Mapping Spec" />
                ) : null}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => navigation.toStitches()}
                  className="gap-1.5 text-xs"
                >
                  <Workflow className="h-3.5 w-3.5" />
                  <span>View in Stitches Canvas</span>
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      ) : null}

      <MapperPipelineConfigCard
        stitchName={stitchName}
        onStitchNameChange={handleStitchNameChange}
        connections={connectionsView.data ?? []}
        catalogAppsById={catalogAppsById}
        sourceConnectionId={sourceConnectionId}
        selectedSourceConnection={selectedSourceConnection}
        onSourceConnectionChange={(val) => {
          setSourceConnectionId(val);
          setStreamName('');
          resetMappingDraft();
        }}
        streamName={streamName}
        selectedEntity={selectedEntity}
        availableEntities={availableEntities}
        onStreamNameChange={(val) => {
          setStreamName(val);
          resetMappingDraft();
        }}
        targetConnectionId={targetConnectionId}
        selectedTargetConnection={selectedTargetConnection}
        onTargetConnectionChange={(val) => {
          setTargetConnectionId(val);
          setTargetTopic('');
          setCustomTargetFields(null);
          resetMappingDraft();
        }}
        targetTopic={targetTopic}
        availableDestinationEntities={availableDestinationEntities}
        onTargetTopicChange={(val) => {
          setTargetTopic(val);
          setCustomTargetFields(null);
          resetMappingDraft();
        }}
        onRequestCustomSchema={() => {
          setSchemaSheetProblem(null);
          setPendingCustomTopic(targetTopic || '');
          setSchemaModalOpen(true);
        }}
      />

      {!isPipelineConfigured || !activeCanonicalModel ? (
        <Card className="border-dashed border-2 border-border bg-muted/15 py-12">
          <CardContent className="flex flex-col items-center justify-center text-center space-y-2.5">
            <IpEmptyStateIllustration variant="mapper" />
            <p className="text-sm font-semibold text-foreground">
              {!isSourceSelected && !isDestinationSelected
                ? 'Configure Source and Destination'
                : !isSourceSelected
                  ? 'Source Configuration Incomplete'
                  : 'Destination Configuration Incomplete'}
            </p>
            <p className="text-xs text-muted-foreground max-w-md">
              {!isSourceSelected && !isDestinationSelected
                ? 'Select a Source Connection & Entity on the left, and a Destination Connection & Topic/Entity on the right to configure field mapping.'
                : !isSourceSelected
                  ? 'Select a Source Connection and Entity on the left to resolve the normalized canonical schema.'
                  : 'Select a Destination Connection and enter the Destination Topic, Entity, or Directory on the right to proceed.'}
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          <MapperWorkspaceTabs
            activeCanonicalModel={activeCanonicalModel}
            targetTopic={targetTopic}
            targetFields={targetFields}
            mappingRules={mappingRules}
            mappedCount={mappedCount}
            requiredUnmappedCount={requiredUnmappedCount}
            customContractJson={customContractJson}
            onCustomContractJsonChange={setCustomContractJson}
            onApplyTargetFields={handleApplyTargetFields}
            onClearCustomContract={handleClearCustomContract}
            onUpdateMappingRule={updateMappingRule}
          />

          <MapperLivePreviewCard
            activeCanonicalModel={activeCanonicalModel}
            targetTopic={targetTopic}
            mappedCount={mappedCount}
            requiredUnmappedCount={requiredUnmappedCount}
            liveProjectedOutput={liveProjectedOutput}
            isServerVerified={serverPreviewResult !== null}
            unresolvedGemFields={serverPreviewResult?.unresolvedGemFields ?? []}
            gemSampleOverrides={gemSampleOverrides}
            onGemSampleOverrideChange={(overrideKey, value) => {
              invalidatePreviewState();
              setGemSampleOverrides((prev) => ({ ...prev, [overrideKey]: value }));
            }}
          />
        </>
      )}

      <DestinationSchemaSheet
        open={schemaModalOpen}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setSchemaSheetProblem(null);
          setSchemaModalOpen(nextOpen);
        }}
        pendingCustomTopic={pendingCustomTopic}
        onPendingCustomTopicChange={setPendingCustomTopic}
        customContractJson={customContractJson}
        onCustomContractJsonChange={setCustomContractJson}
        onClearCustomContract={handleClearCustomContract}
        isSaving={addConnectionEntityMutation.isPending}
        problem={schemaSheetProblem}
        onApplyAndSelect={async () => {
          setSchemaSheetProblem(null);
          const topicToSet = pendingCustomTopic.trim() || targetTopic.trim();
          if (!topicToSet) {
            setSchemaSheetProblem({
              code: ApiErrorCode.VALIDATION_ERROR,
              status: 400,
              message: 'Please enter a Destination Entity, Topic, or Directory name.',
            });
            return;
          }
          const res = inferSchemaFromSampleJson(customContractJson);
          if (res.error) {
            setSchemaSheetProblem({
              code: ApiErrorCode.VALIDATION_ERROR,
              status: 400,
              message: res.error,
            });
            return;
          }

          if (targetConnectionId) {
            const saveRes = await addConnectionEntityMutation.mutateAsync({
              streamName: topicToSet,
              fields: res.fields.map((f) => ({
                name: f.name,
                dataType: f.type,
                nullable: !f.required,
                description: f.description ?? null,
              })),
            });
            if (!saveRes.ok) {
              setSchemaSheetProblem(saveRes.error);
              return;
            }
          }

          setTargetTopic(topicToSet);
          setCustomTargetFields(res.fields);
          resetMappingDraft();
          setSchemaModalOpen(false);
          toast.success(
            `Configured destination "${topicToSet}" with ${res.fields.length} wire fields.`,
          );
        }}
      />
    </div>
  );
}
