import { zodResolver } from '@hookform/resolvers/zod';
import {
  ApiErrorCode,
  type ApiProblem,
  Button,
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
  FormSection,
  Input,
  MonacoCodeEditor,
  MonacoFileToolbarVisibility,
} from '@soopa/ui';
import { ArrowLeft, Braces } from 'lucide-react';
import React, { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import {
  useCreateSimulatorEntityMutation,
  useSimulatorCanonicalPresetsQuery,
  useSimulatorEntitiesQuery,
  useUpdateSimulatorEntityMutation,
} from '../../application/use-simulator-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  type SimulatorCanonicalPreset,
  type SimulatorEntity,
  SimulatorVelocityMode,
} from '../../domain/simulator';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { SimulatorCanonicalPresetPicker } from './SimulatorCanonicalPresetPicker';
import { SimulatorPushCadenceFields } from './SimulatorPushCadenceFields';
import {
  buildSimulatorPushConfig,
  createInitialSimulatorFormValues,
  findDuplicateSimulatorEntityError,
  inferSimulatorEntityNameFromFilename,
  parseSimulatorBlueprint,
  type SimulatorEntityFormValues,
  simulatorEntityFormSchema,
} from './simulator-entity-schema';

export interface SimulatorEntityFormViewProps {
  readonly connectionId: string;
  readonly editingEntity?: SimulatorEntity | null;
  readonly onProblem: (problem: ApiProblem | null) => void;
  readonly onCancel: () => void;
  readonly onEntitySaved?: (entity: SimulatorEntity) => void;
}

export function SimulatorEntityFormView({
  connectionId,
  editingEntity,
  onProblem,
  onCancel,
  onEntitySaved,
}: SimulatorEntityFormViewProps): React.JSX.Element {
  const { hasCapability } = useIpWorkspace();
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const blueprintLabelId = useId();
  const isEditing = Boolean(editingEntity);
  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [selectedPresetType, setSelectedPresetType] = useState<string | null>(null);

  const form = useForm<SimulatorEntityFormValues>({
    resolver: zodResolver(simulatorEntityFormSchema),
    defaultValues: createInitialSimulatorFormValues(editingEntity),
  });

  const canReadSimulatorMetadata = canReadFlows && canWriteFlows;
  const existingEntitiesView = useSimulatorEntitiesQuery(
    canReadSimulatorMetadata ? connectionId : '',
  );
  const canonicalPresetsView = useSimulatorCanonicalPresetsQuery(
    canReadSimulatorMetadata && !isEditing ? connectionId : '',
    canReadSimulatorMetadata && !isEditing,
  );
  const createMutation = useCreateSimulatorEntityMutation(connectionId);
  const updateMutation = useUpdateSimulatorEntityMutation(connectionId);
  const isSubmitting = createMutation.isPending || updateMutation.isPending;

  const pushMode = form.watch('pushMode');
  const presets = canonicalPresetsView.data ?? [];
  const selectedPreset = presets.find((p) => p.canonicalType === selectedPresetType) ?? null;

  const handleSelectPreset = (preset: SimulatorCanonicalPreset | null): void => {
    setLocalError(null);
    if (!preset) {
      setSelectedPresetType(null);
      return;
    }
    setSelectedPresetType(preset.canonicalType);
    form.setValue('entityName', preset.streamName, { shouldValidate: true });
    form.setValue('primaryKeyField', preset.primaryKey, { shouldValidate: true });
    form.setValue('jsonContent', JSON.stringify(preset.samplePayload, null, 2), {
      shouldValidate: true,
    });
  };

  if (!canWriteFlows) {
    return (
      <IpAccessRestrictedCard
        title="Simulator Entity Editing Restricted"
        description="Creating or editing simulator entity definitions requires flow write permissions in this tenant."
        requiredCapability={IpCapability.FLOWS_WRITE}
        backLabel="Back to Simulator Entities"
        onBack={onCancel}
      />
    );
  }

  const handleFormatBlueprint = (): void => {
    const outcome = parseSimulatorBlueprint(form.getValues('jsonContent'));
    if (!outcome.ok) {
      setLocalError(outcome.reason);
      return;
    }
    setLocalError(null);
    form.setValue('jsonContent', outcome.formatted, { shouldValidate: true });
  };

  const onSubmit = form.handleSubmit(async (values) => {
    if (isSubmitting) {
      return;
    }
    setLocalError(null);
    onProblem(null);

    const duplicateError = findDuplicateSimulatorEntityError(
      existingEntitiesView.data ?? [],
      values.entityName,
      editingEntity?.id,
    );
    if (duplicateError) {
      setLocalError(duplicateError);
      return;
    }

    const blueprintOutcome = parseSimulatorBlueprint(values.jsonContent);
    if (!blueprintOutcome.ok) {
      setLocalError(blueprintOutcome.reason);
      return;
    }

    const pushOutcome = buildSimulatorPushConfig(values);
    if (!pushOutcome.ok) {
      setLocalError(pushOutcome.error);
      return;
    }

    const normalizedPrimaryKey = values.primaryKeyField.trim() || null;
    const existingCursor = editingEntity?.cursorField ?? null;

    const effectivePushConfig =
      editingEntity && editingEntity.pushMode === values.pushMode
        ? { ...editingEntity.pushConfig, ...pushOutcome.config }
        : pushOutcome.config;

    const effectiveVelocityMode =
      editingEntity?.velocityMode ?? SimulatorVelocityMode.ENTITY_TRANSACTIONAL;

    try {
      const res = editingEntity
        ? await updateMutation.mutateAsync({
            entityId: editingEntity.id,
            input: {
              entityName: values.entityName,
              sampleBlueprint: blueprintOutcome.parsed,
              primaryKeyField: normalizedPrimaryKey,
              cursorField: existingCursor,
              pushMode: values.pushMode,
              pushConfig: effectivePushConfig,
              velocityMode: effectiveVelocityMode,
            },
          })
        : await createMutation.mutateAsync({
            entityName: values.entityName,
            sampleBlueprint: blueprintOutcome.parsed,
            primaryKeyField: normalizedPrimaryKey,
            cursorField: selectedPreset?.cursorField ?? null,
            pushMode: values.pushMode,
            pushConfig: pushOutcome.config,
            velocityMode: effectiveVelocityMode,
          });

      if (!res.ok) {
        onProblem(res.error);
        return;
      }

      toast.success(
        isEditing
          ? `Entity "${res.value.entityName}" updated in this Simulator connection (v${res.value.version}).`
          : `Entity "${res.value.entityName}" created in this Simulator connection.`,
      );
      onEntitySaved?.(res.value);
    } catch (caught) {
      onProblem({
        code: ApiErrorCode.SERVER_ERROR,
        status: 500,
        message:
          caught instanceof Error
            ? caught.message
            : 'Unexpected error while saving simulator entity.',
      });
    }
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label="Back to Simulator Entities"
            onClick={onCancel}
            className="h-8 w-8 shrink-0"
          >
            <ArrowLeft aria-hidden="true" className="h-4 w-4" />
          </Button>
          <div>
            <h2 className="text-base font-semibold text-foreground">
              {isEditing ? `Edit Entity "${editingEntity?.entityName}"` : 'Create Simulator Entity'}
            </h2>
            <p className="text-xs text-muted-foreground">
              Define the entity stream name, emission cadence, and JSON sample blueprint.
            </p>
          </div>
        </div>
      </div>

      <Form {...form}>
        <form method="post" onSubmit={(e) => void onSubmit(e)} className="space-y-6">
          {localError ? (
            <div
              role="alert"
              aria-live="polite"
              className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {localError}
            </div>
          ) : null}

          <FormSection
            title="Entity Identity & Delivery Cadence"
            description="Select a predefined normalized table or configure a custom Replica-Only stream."
          >
            {!isEditing ? (
              <SimulatorCanonicalPresetPicker
                presets={presets}
                selectedPresetType={selectedPresetType}
                isLoading={canonicalPresetsView.isLoading}
                problemMessage={canonicalPresetsView.problem?.message ?? null}
                disabled={isSubmitting}
                onSelectPreset={handleSelectPreset}
              />
            ) : null}

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="entityName"
                render={({ field }) => (
                  <FormItem className="space-y-1.5">
                    <FormLabel>Entity Name *</FormLabel>
                    <FormControl>
                      <Input
                        {...field}
                        onChange={(e) => {
                          field.onChange(e);
                          if (
                            selectedPreset &&
                            e.target.value.trim() !== selectedPreset.streamName
                          ) {
                            setSelectedPresetType(null);
                          }
                        }}
                        name="entity_name"
                        placeholder="orders"
                        autoCorrect="off"
                        autoCapitalize="off"
                        spellCheck={false}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="primaryKeyField"
                render={({ field }) => (
                  <FormItem className="space-y-1.5">
                    <FormLabel>Primary Key</FormLabel>
                    <FormControl>
                      <Input
                        {...field}
                        name="primary_key_field"
                        placeholder="Auto-detected (e.g. id, order_id)"
                        autoCorrect="off"
                        autoCapitalize="off"
                        spellCheck={false}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            <SimulatorPushCadenceFields control={form.control} pushMode={pushMode} />
          </FormSection>

          <FormSection
            title="Entity Blueprint (JSON)"
            description="Provide a JSON sample object or array used to synthesize realistic simulated records."
            footer={
              <>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isSubmitting}
                  onClick={onCancel}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={isSubmitting}>
                  {isSubmitting
                    ? isEditing
                      ? 'Saving Entity...'
                      : 'Creating Entity...'
                    : isEditing
                      ? 'Save Entity'
                      : 'Create Entity'}
                </Button>
              </>
            }
          >
            <FormField
              control={form.control}
              name="jsonContent"
              render={({ field }) => (
                <FormItem className="space-y-1.5">
                  <FormLabel id={blueprintLabelId}>Entity Blueprint (JSON) *</FormLabel>
                  <FormControl>
                    <MonacoCodeEditor
                      ariaLabelledBy={blueprintLabelId}
                      value={field.value}
                      onChange={(nextValue) => {
                        setLocalError(null);
                        field.onChange(nextValue);
                      }}
                      language="json"
                      height={280}
                      fileUpload={{
                        accept: '.json,application/json',
                        buttonLabel: uploadedFileName ? 'Replace .json' : 'Upload .json',
                        statusText: uploadedFileName,
                        toolbarVisibility: MonacoFileToolbarVisibility.ALWAYS,
                        transformLoadedFile: (rawText, file) => {
                          const parsedOutcome = parseSimulatorBlueprint(rawText, file.name);
                          if (!parsedOutcome.ok) {
                            return parsedOutcome;
                          }
                          return { ok: true, content: parsedOutcome.formatted };
                        },
                        onFileAccepted: (file) => {
                          setUploadedFileName(file.name);
                          setSelectedPresetType(null);
                          setLocalError(null);
                          const currentName = form.getValues('entityName').trim();
                          if (!currentName) {
                            form.setValue(
                              'entityName',
                              inferSimulatorEntityNameFromFilename(file.name),
                            );
                          }
                        },
                        extraActions: (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={handleFormatBlueprint}
                            className="h-7 gap-1.5 px-2.5 text-xs"
                          >
                            <Braces className="h-3.5 w-3.5" />
                            <span>Format</span>
                          </Button>
                        ),
                      }}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
          </FormSection>
        </form>
      </Form>
    </div>
  );
}
