import { zodResolver } from '@hookform/resolvers/zod';
import {
  type ApiProblem,
  Button,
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
  StatusBadge,
  StatusTone,
  Switch,
  Textarea,
} from '@soopa/ui';
import React, { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { useMappingSpecsQuery } from '../../application/use-mapping-spec-queries';
import { useHandlersQuery, useRegisterStitchMutation } from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Stitch, StitchCondition } from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { ConditionRuleBuilder, sanitizeConditionForWire } from './ConditionRuleBuilder';

const NONE_OPTION_VALUE = '__none__';

const createStitchSchema = z.object({
  workflowId: z.string().trim().min(1, 'Select an integration handler.'),
  name: z.string().trim().max(120, 'Pipeline name must be 120 characters or fewer.'),
  description: z.string().max(500, 'Description must be 500 characters or fewer.'),
  canonicalEventType: z.string().trim().min(1, 'L3 canonical event type is required.'),
  targetConnectionId: z.string().min(1),
  mappingSpecId: z.string().min(1),
  idempotencyKeyField: z.string().trim().min(1, 'Idempotency key field is required.'),
  concurrencyKeyField: z.string().trim().optional(),
  isActive: z.boolean(),
});

type CreateStitchFormValues = z.infer<typeof createStitchSchema>;

export interface CreateStitchPageProps {
  readonly onBack?: () => void;
  readonly onCreated?: (stitch: Stitch) => void;
}

export function CreateStitchPage({
  onBack,
  onCreated,
}: CreateStitchPageProps = {}): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [condition, setCondition] = useState<StitchCondition | null>(null);

  const handlersView = useHandlersQuery(canWriteFlows);
  const connectionsView = useConnectionsQuery(undefined, canWriteFlows);
  const catalogAppsById = useCatalogAppLookup(canWriteFlows);
  const mappingSpecsView = useMappingSpecsQuery(undefined, canWriteFlows);
  const registerMutation = useRegisterStitchMutation();

  const handlerOptions = handlersView.data ?? [];
  const connections = connectionsView.data ?? [];
  const mappingSpecs = mappingSpecsView.data ?? [];

  const firstHandlerId = handlerOptions[0]?.id ?? '';

  const form = useForm<CreateStitchFormValues>({
    resolver: zodResolver(createStitchSchema),
    defaultValues: {
      workflowId: firstHandlerId,
      name: '',
      description: '',
      canonicalEventType: 'RECORD_EVENT',
      targetConnectionId: NONE_OPTION_VALUE,
      mappingSpecId: NONE_OPTION_VALUE,
      idempotencyKeyField: 'id',
      concurrencyKeyField: '',
      isActive: true,
    },
  });

  useEffect(() => {
    if (!form.getValues('workflowId') && firstHandlerId) {
      form.setValue('workflowId', firstHandlerId, { shouldValidate: true });
    }
  }, [firstHandlerId, form]);

  const selectedHandlerId = form.watch('workflowId');
  const selectedHandler = handlerOptions.find((h) => h.id === selectedHandlerId) ?? null;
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
          title="Register Stitch Pipeline"
          backButton={{
            label: 'Stitches',
            onClick: handleBack,
          }}
        />
        <IpAccessRestrictedCard
          title="Stitch Registration Restricted"
          description="Registering or modifying Stitch workflows requires flow write permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_WRITE}
          backLabel="Back to Stitches"
          onBack={handleBack}
        />
      </div>
    );
  }

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    const res = await registerMutation.mutateAsync({
      workflowId: values.workflowId,
      name: values.name,
      description: values.description.trim(),
      targetConnectionId:
        values.targetConnectionId !== NONE_OPTION_VALUE ? values.targetConnectionId : null,
      mappingSpecId: values.mappingSpecId !== NONE_OPTION_VALUE ? values.mappingSpecId : null,
      condition: sanitizeConditionForWire(condition),
      canonicalEventType: values.canonicalEventType,
      idempotencyKeyField: values.idempotencyKeyField || 'id',
      concurrencyKeyField: values.concurrencyKeyField?.trim() || null,
      isActive: values.isActive,
    });

    if (!res.ok) {
      setProblem(res.error);
      return;
    }

    toast.success(`Registered Stitch pipeline '${res.value.name || res.value.id}'.`);
    if (onCreated) {
      onCreated(res.value);
    } else {
      navigation.toStitches();
    }
  });

  const isCatalogLoading = handlersView.isLoading;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Register Stitch Pipeline"
        description="Bind an L3 Canonical Event Type to a registered integration handler, target connection, and optional declarative routing rules."
        backButton={{
          label: 'Stitches',
          onClick: handleBack,
        }}
      />

      <ApiProblemBanner
        problem={
          problem ?? handlersView.problem ?? connectionsView.problem ?? mappingSpecsView.problem
        }
        onRetry={() => {
          setProblem(null);
          void handlersView.refetch();
          void connectionsView.refetch();
          void mappingSpecsView.refetch();
        }}
      />

      {isCatalogLoading ? (
        <Skeleton className="h-72 w-full rounded-xl" />
      ) : (
        <Form {...form}>
          <form onSubmit={(e) => void onSubmit(e)} className="space-y-6">
            <FormSection
              title="Pipeline Binding"
              description="Choose the integration handler, canonical event trigger, destination connection, and optional mapping specification."
            >
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="name"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Pipeline Name</FormLabel>
                      <FormControl>
                        <Input {...field} placeholder="e.g. Outbound Device Reading Sync" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />

                <FormField
                  control={form.control}
                  name="workflowId"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Integration Handler</FormLabel>
                      <Select
                        value={field.value}
                        onValueChange={(val) => {
                          if (val) field.onChange(val);
                        }}
                      >
                        <FormControl>
                          <SelectTrigger aria-label="Select integration handler">
                            <SelectValue placeholder="Choose integration handler" />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {handlerOptions.map((handler) => (
                            <SelectItem key={handler.id} value={handler.id}>
                              {handler.name} ({handler.id})
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {selectedHandler ? (
                        <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[0.8rem] text-muted-foreground">
                          <StatusBadge
                            label={selectedHandler.priority}
                            tone={
                              selectedHandler.priority === 'REALTIME'
                                ? StatusTone.HEALTHY
                                : StatusTone.NEUTRAL
                            }
                          />
                          {selectedHandler.tags.map((tag) => (
                            <StatusBadge key={tag} label={tag} tone={StatusTone.REPLAY} />
                          ))}
                          {selectedHandler.description ? (
                            <span className="text-xs text-muted-foreground">
                              {selectedHandler.description}
                            </span>
                          ) : null}
                        </div>
                      ) : null}
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              <FormField
                control={form.control}
                name="description"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Description</FormLabel>
                    <FormControl>
                      <Textarea
                        {...field}
                        placeholder="Operational purpose, SLA, and target systems..."
                        className="resize-none"
                        rows={2}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <FormField
                  control={form.control}
                  name="canonicalEventType"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>L3 Canonical Event Type</FormLabel>
                      <FormControl>
                        <Input {...field} placeholder="e.g. ASSET_EVENT" className="font-mono" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />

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
                              <SelectValue placeholder="None (Resolved dynamically)">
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
                            <SelectValue placeholder="None (direct canonical projection)" />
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
            </FormSection>

            <FormSection
              title="Routing Conditions & Execution Controls"
              description="Define optional recursive routing filters, idempotency deduplication, concurrency keys, and initial dispatch state."
              footer={
                <>
                  <Button type="button" variant="outline" size="sm" onClick={handleBack}>
                    Cancel
                  </Button>
                  <Button type="submit" size="sm" disabled={registerMutation.isPending}>
                    {registerMutation.isPending ? 'Registering...' : 'Register Stitch'}
                  </Button>
                </>
              }
            >
              <ConditionRuleBuilder value={condition} onChange={setCondition} />

              <div className="grid grid-cols-1 gap-4 pt-2 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="idempotencyKeyField"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Idempotency Key Field</FormLabel>
                      <FormControl>
                        <Input {...field} placeholder="id" className="font-mono" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />

                <FormField
                  control={form.control}
                  name="concurrencyKeyField"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Concurrency Key Field (Optional)</FormLabel>
                      <FormControl>
                        <Input {...field} placeholder="e.g. device_id" className="font-mono" />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              <div className="rounded-lg border border-border bg-muted/20 p-4">
                <FormField
                  control={form.control}
                  name="isActive"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between space-y-0">
                      <div>
                        <FormLabel className="font-semibold">Initial Pipeline State</FormLabel>
                        <FormDescription>
                          {isActive
                            ? 'Active and processing inbound events'
                            : 'Paused (events will not trigger runs)'}
                        </FormDescription>
                      </div>
                      <FormControl>
                        <Switch checked={field.value} onCheckedChange={field.onChange} />
                      </FormControl>
                    </FormItem>
                  )}
                />
              </div>
            </FormSection>
          </form>
        </Form>
      )}
    </div>
  );
}
