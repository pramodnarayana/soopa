import { zodResolver } from '@hookform/resolvers/zod';
import {
  type ApiProblem,
  Button,
  CopyableIdPill,
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  FormSection,
  Input,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Switch,
  Textarea,
} from '@soopa/ui';
import React, { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { useMappingSpecsQuery } from '../../application/use-mapping-spec-queries';
import { useStitchesQuery, useUpdateStitchMutation } from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Stitch, StitchCondition } from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { ConditionRuleBuilder, sanitizeConditionForWire } from './ConditionRuleBuilder';

const NONE_OPTION_VALUE = '__none__';

const editStitchSchema = z.object({
  name: z.string().trim().max(120, 'Pipeline name must be 120 characters or fewer.'),
  description: z.string().max(500, 'Description must be 500 characters or fewer.'),
  targetConnectionId: z.string().min(1),
  mappingSpecId: z.string().min(1),
  isActive: z.boolean(),
});

type EditStitchFormValues = z.infer<typeof editStitchSchema>;

export interface EditStitchPageProps {
  readonly stitchId?: string;
  readonly initialStitch?: Stitch | null;
  readonly onBack?: () => void;
  readonly onSaved?: (stitch: Stitch) => void;
}

export function EditStitchPage({
  stitchId,
  initialStitch = null,
  onBack,
  onSaved,
}: EditStitchPageProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const stitchesView = useStitchesQuery(canWriteFlows);
  const connectionsView = useConnectionsQuery(undefined, canWriteFlows);
  const catalogAppsById = useCatalogAppLookup(canWriteFlows);
  const mappingSpecsView = useMappingSpecsQuery(undefined, canWriteFlows);
  const updateMutation = useUpdateStitchMutation();

  const stitch =
    initialStitch ?? (stitchesView.data ?? []).find((item) => item.id === stitchId) ?? null;
  const connections = connectionsView.data ?? [];
  const mappingSpecs = mappingSpecsView.data ?? [];
  const hydratedStitchIdRef = useRef<string | null>(stitch?.id ?? null);
  const [condition, setCondition] = useState<StitchCondition | null>(stitch?.condition ?? null);

  const form = useForm<EditStitchFormValues>({
    resolver: zodResolver(editStitchSchema),
    defaultValues: {
      name: stitch?.name ?? '',
      description: stitch?.description ?? '',
      targetConnectionId: stitch?.targetConnectionId ?? NONE_OPTION_VALUE,
      mappingSpecId: stitch?.mappingSpecId ?? NONE_OPTION_VALUE,
      isActive: stitch?.isActive ?? true,
    },
  });

  useEffect(() => {
    if (stitch && hydratedStitchIdRef.current !== stitch.id) {
      hydratedStitchIdRef.current = stitch.id;
      form.reset({
        name: stitch.name ?? '',
        description: stitch.description ?? '',
        targetConnectionId: stitch.targetConnectionId ?? NONE_OPTION_VALUE,
        mappingSpecId: stitch.mappingSpecId ?? NONE_OPTION_VALUE,
        isActive: stitch.isActive,
      });
      setCondition(stitch.condition ?? null);
    }
  }, [stitch, form]);

  const isActive = form.watch('isActive');

  const handleBack = (): void => {
    if (onBack) {
      onBack();
    } else {
      navigation.toStitches();
    }
  };

  if (!canWriteFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Edit Stitch Pipeline"
          backButton={{
            label: 'Stitches',
            onClick: handleBack,
          }}
        />
        <IpAccessRestrictedCard
          title="Stitch Modification Restricted"
          description="Editing Stitch workflow configuration requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Stitches"
          onBack={handleBack}
        />
      </div>
    );
  }

  const onSubmit = form.handleSubmit(async (values) => {
    if (!stitch) return;
    setProblem(null);
    const res = await updateMutation.mutateAsync({
      stitchId: stitch.id,
      input: {
        name: values.name,
        description: values.description.trim(),
        targetConnectionId:
          values.targetConnectionId !== NONE_OPTION_VALUE ? values.targetConnectionId : null,
        mappingSpecId: values.mappingSpecId !== NONE_OPTION_VALUE ? values.mappingSpecId : null,
        condition: sanitizeConditionForWire(condition),
        isActive: values.isActive,
      },
    });

    if (!res.ok) {
      setProblem(res.error);
      return;
    }

    toast.success(`Updated Stitch pipeline '${res.value.name || res.value.id}'.`);
    if (onSaved) {
      onSaved(res.value);
    } else {
      navigation.toStitches();
    }
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title={
          stitch ? `Edit Stitch "${stitch.name || stitch.workflowId}"` : 'Edit Stitch Pipeline'
        }
        description="Update metadata, target connection, routing condition rules, Field Mapping Spec, and operational dispatch state."
        backButton={{
          label: 'Stitches',
          onClick: handleBack,
        }}
      />

      <ApiProblemBanner
        problem={
          problem ?? stitchesView.problem ?? connectionsView.problem ?? mappingSpecsView.problem
        }
        onRetry={() => {
          setProblem(null);
          void stitchesView.refetch();
          void connectionsView.refetch();
          void mappingSpecsView.refetch();
        }}
      />

      {!stitch && stitchesView.isLoading ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : !stitch ? (
        <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Stitch pipeline <span className="font-mono text-foreground">{stitchId}</span> was not
          found.
        </div>
      ) : (
        <Form {...form}>
          <form onSubmit={(e) => void onSubmit(e)} className="space-y-6">
            <FormSection
              title="Stitch Configuration"
              description="Review immutable handler identity and update target connection, routing filters, and dispatch state."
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
              <div className="grid grid-cols-1 gap-4 rounded-lg border border-border bg-muted/40 p-3 sm:grid-cols-2">
                <div>
                  <span className="block text-xs text-muted-foreground">Stitch ID</span>
                  <CopyableIdPill value={stitch.id} />
                </div>
                <div>
                  <span className="block text-xs text-muted-foreground">Integration Handler</span>
                  <span className="font-mono text-sm font-semibold text-foreground">
                    {stitch.workflowId}
                  </span>
                </div>
              </div>

              <FormField
                control={form.control}
                name="name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Pipeline Name</FormLabel>
                    <FormControl>
                      <Input {...field} placeholder="e.g. Outbound Record Sync" />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="description"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Description</FormLabel>
                    <FormControl>
                      <Textarea
                        {...field}
                        placeholder="Operational purpose, SLA, and routing notes..."
                        className="resize-none"
                        rows={2}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="targetConnectionId"
                  render={({ field }) => {
                    const selectedTargetConn =
                      field.value && field.value !== NONE_OPTION_VALUE
                        ? connections.find((c) => c.id === field.value)
                        : undefined;
                    const selectedTargetApp = selectedTargetConn
                      ? catalogAppsById.get(selectedTargetConn.appId)
                      : undefined;
                    return (
                      <FormItem>
                        <FormLabel>Target Connection</FormLabel>
                        <Select
                          value={field.value}
                          onValueChange={(val) => {
                            if (val) field.onChange(val);
                          }}
                        >
                          <FormControl>
                            <SelectTrigger aria-label="Select target connection">
                              <SelectValue placeholder="None (Resolved by Handler)">
                                {selectedTargetConn ? (
                                  <span className="inline-flex items-center gap-2 truncate">
                                    <ConnectorIcon
                                      appId={selectedTargetConn.appId}
                                      displayName={selectedTargetConn.name}
                                      iconUrl={selectedTargetApp?.iconUrl}
                                      category={selectedTargetApp?.category}
                                      runtimeArchitecture={selectedTargetApp?.runtimeArchitecture}
                                      size="xs"
                                    />
                                    <span className="truncate">
                                      {selectedTargetConn.name} ({selectedTargetConn.appId})
                                    </span>
                                  </span>
                                ) : field.value === NONE_OPTION_VALUE ? (
                                  'None (Resolved by Handler)'
                                ) : undefined}
                              </SelectValue>
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            <SelectItem value={NONE_OPTION_VALUE}>
                              None (Resolved by Handler)
                            </SelectItem>
                            {connections.map((conn) => {
                              const catalogApp = catalogAppsById.get(conn.appId);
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
                        <FormMessage />
                      </FormItem>
                    );
                  }}
                />

                <FormField
                  control={form.control}
                  name="mappingSpecId"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Associated Field Mapping Spec</FormLabel>
                      <Select
                        value={field.value}
                        onValueChange={(val) => {
                          if (val) field.onChange(val);
                        }}
                      >
                        <FormControl>
                          <SelectTrigger aria-label="Select mapping specification">
                            <SelectValue placeholder="None (Direct canonical pass-through)" />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          <SelectItem value={NONE_OPTION_VALUE}>
                            None (Direct Canonical Pass-Through)
                          </SelectItem>
                          {mappingSpecs.map((spec) => (
                            <SelectItem key={spec.id} value={spec.id}>
                              {spec.name} ({spec.targetEntityName})
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              <ConditionRuleBuilder value={condition} onChange={setCondition} />

              <FormField
                control={form.control}
                name="isActive"
                render={({ field }) => (
                  <FormItem className="flex items-center justify-between space-y-0 rounded-lg border border-border bg-muted/20 p-4">
                    <div>
                      <FormLabel className="font-semibold">Pipeline Dispatch State</FormLabel>
                      <FormDescription>
                        {isActive
                          ? 'ACTIVE · Receiving and triggering handler runs'
                          : 'PAUSED · Incoming events ignored'}
                      </FormDescription>
                    </div>
                    <FormControl>
                      <Switch checked={field.value} onCheckedChange={field.onChange} />
                    </FormControl>
                  </FormItem>
                )}
              />
            </FormSection>
          </form>
        </Form>
      )}
    </div>
  );
}
