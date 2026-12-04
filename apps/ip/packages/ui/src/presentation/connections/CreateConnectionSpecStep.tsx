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
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { CheckCircle2, PlugZap } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import {
  useCheckConnectionMutation,
  useCreateConnectionMutation,
} from '../../application/use-connection-queries';
import { type AppSpec, isIngressGateway } from '../../domain/catalog';
import { normalizeAuthType } from '../../domain/catalog-auth';
import type { ConnectionCheckResult } from '../../domain/connection';
import { AuthType, ConnectorPropertyKey, UNIVERSAL_SIMULATOR_APP_ID } from '../../domain/enums';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { buildFailedCheckProblem, isConnectionSnapshotVerified } from './connection-preflight';
import {
  isPropertyVisible,
  isSecretConnectorProperty,
  resolvePropertyLabel,
  SpecFormRenderer,
  splitSpecFormValues,
} from './SpecFormRenderer';

function buildConnectionFormSchema(spec: AppSpec) {
  return z
    .object({
      connectionName: z.string().trim().min(1, 'Connection name is required.'),
      properties: z.record(z.string(), z.unknown()),
    })
    .superRefine((values, ctx) => {
      for (const prop of spec.properties) {
        if (!prop.required) continue;
        if (!isPropertyVisible(prop, values.properties, spec.properties)) continue;
        const val = values.properties[prop.name] ?? prop.defaultValue;
        if (val === undefined || val === null || String(val).trim().length === 0) {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            path: ['properties', prop.name],
            message: `${resolvePropertyLabel(prop)} is required.`,
          });
        }
      }
    });
}

type CreateConnectionFormValues = {
  connectionName: string;
  properties: Record<string, unknown>;
};

export interface CreateConnectionSpecStepProps {
  readonly spec: AppSpec;
  readonly iconUrl?: string | null;
  readonly defaultName: string;
  readonly onChangeConnector?: () => void;
  readonly onCancel: () => void;
  readonly onCreated: (connectionId: string) => void;
}

export function CreateConnectionSpecStep({
  spec,
  iconUrl,
  defaultName,
  onChangeConnector,
  onCancel,
  onCreated,
}: CreateConnectionSpecStepProps): React.JSX.Element {
  const schema = useMemo(() => buildConnectionFormSchema(spec), [spec]);
  const form = useForm<CreateConnectionFormValues>({
    resolver: zodResolver(schema),
    mode: 'onChange',
    defaultValues: {
      connectionName: defaultName,
      properties: {},
    },
  });

  const [verifiedSnapshot, setVerifiedSnapshot] = useState<string | null>(null);
  const [checkResult, setCheckResult] = useState<ConnectionCheckResult | null>(null);
  const [problem, setProblem] = useState<ApiProblem | null>(null);

  const checkMutation = useCheckConnectionMutation();
  const createMutation = useCreateConnectionMutation();
  const { tenantSlug, baseUrl } = useIpWorkspace();
  const isUniversalSimulator = spec.appId === UNIVERSAL_SIMULATOR_APP_ID;
  const isIngress = isIngressGateway(spec);

  const connectionName = form.watch('connectionName');
  const formValues = form.watch('properties');
  const currentSnapshot = useMemo(() => JSON.stringify(formValues), [formValues]);
  const isVerified = isConnectionSnapshotVerified(currentSnapshot, verifiedSnapshot, checkResult);

  const hasRequiredFields = useMemo(() => {
    if (connectionName.trim().length === 0) return false;
    for (const prop of spec.properties) {
      if (!prop.required) continue;
      if (!isPropertyVisible(prop, formValues, spec.properties)) continue;
      const val = formValues[prop.name] ?? prop.defaultValue;
      if (val === undefined || val === null || String(val).trim().length === 0) {
        return false;
      }
    }
    return true;
  }, [connectionName, spec.properties, formValues]);

  const canSave = hasRequiredFields && !createMutation.isPending;

  const resolveEffectiveAuthType = (): string => {
    const secProtocolVal =
      (formValues[ConnectorPropertyKey.SECURITY_PROTOCOL] as string | undefined) ??
      (spec.properties.find((p) => p.name === ConnectorPropertyKey.SECURITY_PROTOCOL)
        ?.defaultValue as string | undefined);

    if (secProtocolVal) {
      const normalized = secProtocolVal.trim().toUpperCase();
      if (normalized === 'PLAINTEXT' || normalized === 'SSL') {
        return AuthType.NO_AUTH;
      }
      if (normalized === 'SASL_PLAINTEXT') {
        return AuthType.SASL_PLAINTEXT;
      }
      if (normalized === 'SASL_SSL') {
        return AuthType.SASL_SSL;
      }
    }

    const directAuth = formValues[ConnectorPropertyKey.AUTH_TYPE] as string | undefined;
    if (directAuth && directAuth.trim().length > 0) {
      return directAuth;
    }

    const defaultAuthFromProps = spec.properties.find(
      (p) => p.name === ConnectorPropertyKey.AUTH_TYPE,
    )?.defaultValue;
    return typeof defaultAuthFromProps === 'string' ? defaultAuthFromProps : spec.authType;
  };

  const handleRunPreflight = async (): Promise<void> => {
    setProblem(null);
    const effectiveAuth = resolveEffectiveAuthType();
    const normalizedAuth = normalizeAuthType(effectiveAuth);
    if (!normalizedAuth) {
      setProblem({
        code: ApiErrorCode.VALIDATION_ERROR,
        status: 400,
        serverCode: 'UNSUPPORTED_AUTH_TYPE',
        message: `Connector auth type "${effectiveAuth}" is not recognized or supported.`,
      });
      return;
    }
    const { publicConfig, rawCredentials } = splitSpecFormValues(spec.properties, formValues);
    const res = await checkMutation.mutateAsync({
      appId: spec.appId,
      authType: normalizedAuth,
      publicConfig,
      rawCredentials,
    });
    if (!res.ok) {
      setProblem(res.error);
      return;
    }
    if (!res.value.success) {
      setProblem(buildFailedCheckProblem(res.value));
      return;
    }
    setCheckResult(res.value);
    setVerifiedSnapshot(currentSnapshot);
  };

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    const effectiveAuth = resolveEffectiveAuthType();
    const normalizedAuth = normalizeAuthType(effectiveAuth);
    if (!normalizedAuth) {
      setProblem({
        code: ApiErrorCode.VALIDATION_ERROR,
        status: 400,
        serverCode: 'UNSUPPORTED_AUTH_TYPE',
        message: `Connector auth type "${effectiveAuth}" is not recognized or supported.`,
      });
      return;
    }
    const { publicConfig, rawCredentials } = splitSpecFormValues(
      spec.properties,
      values.properties,
    );
    const endpointForFingerprint = isUniversalSimulator
      ? values.connectionName.trim()
      : isIngress && typeof values.properties[ConnectorPropertyKey.ENDPOINT_SLUG] === 'string'
        ? (values.properties[ConnectorPropertyKey.ENDPOINT_SLUG] as string).trim()
        : undefined;
    const res = await createMutation.mutateAsync({
      appId: spec.appId,
      name: values.connectionName.trim(),
      authType: normalizedAuth,
      publicConfig,
      rawCredentials,
      endpointForFingerprint,
    });
    if (!res.ok) {
      setProblem(res.error);
      return;
    }

    // Scrub plaintext secrets from client form state and preflight snapshot immediately after persistence.
    const scrubbedProperties: Record<string, unknown> = { ...values.properties };
    for (const prop of spec.properties) {
      if (isSecretConnectorProperty(prop)) {
        delete scrubbedProperties[prop.name];
      }
    }
    form.reset({
      connectionName: values.connectionName,
      properties: scrubbedProperties,
    });
    setVerifiedSnapshot(null);
    setCheckResult(null);

    toast.success(`Encrypted connection "${res.value.name}" created.`);
    onCreated(res.value.id);
  });

  const propertyFieldErrors = useMemo<Record<string, string | undefined>>(() => {
    const rawErrors = form.formState.errors.properties;
    if (!rawErrors || typeof rawErrors !== 'object') {
      return {};
    }
    const result: Record<string, string | undefined> = {};
    for (const [key, entry] of Object.entries(rawErrors)) {
      if (
        entry &&
        typeof entry === 'object' &&
        'message' in entry &&
        typeof entry.message === 'string'
      ) {
        result[key] = entry.message;
      }
    }
    return result;
  }, [form.formState.errors.properties]);

  return (
    <Form {...form}>
      <form onSubmit={(e) => void onSubmit(e)} className="space-y-6">
        <ApiProblemBanner problem={problem} />

        <FormSection
          title={`${spec.displayName} Configuration`}
          description="Credentials are encrypted at rest before persistence in the Control Plane."
          actions={
            onChangeConnector ? (
              <Button type="button" variant="outline" size="sm" onClick={onChangeConnector}>
                Change Connector
              </Button>
            ) : undefined
          }
          footer={
            <>
              <Button type="button" variant="outline" size="sm" onClick={onCancel}>
                Cancel
              </Button>
              {!isIngress ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={checkMutation.isPending}
                  onClick={() => void handleRunPreflight()}
                  className="gap-1.5"
                >
                  <PlugZap className="h-4 w-4" />
                  <span>{checkMutation.isPending ? 'Testing...' : 'Test Connection'}</span>
                </Button>
              ) : null}
              <Button type="submit" size="sm" disabled={!canSave} className="gap-1.5">
                <span>
                  {createMutation.isPending
                    ? 'Saving...'
                    : isIngress
                      ? 'Create Endpoint'
                      : 'Create Connection'}
                </span>
              </Button>
            </>
          }
        >
          <div className="flex items-center gap-3.5 rounded-xl border border-border/80 bg-muted/30 px-4 py-3">
            <ConnectorIcon
              appId={spec.appId}
              displayName={spec.displayName}
              iconUrl={spec.iconUrl ?? iconUrl}
              category={spec.category}
              size="lg"
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-sm text-foreground">{spec.displayName}</span>
                <StatusBadge label={spec.authType} tone={StatusTone.NEUTRAL} />
                <span className="font-mono text-[11px] text-muted-foreground">
                  {spec.category} · {spec.appId}
                </span>
              </div>
              {spec.description ? (
                <p className="mt-1 text-xs text-muted-foreground">{spec.description}</p>
              ) : null}
            </div>
          </div>

          <FormField
            control={form.control}
            name="connectionName"
            render={({ field }) => (
              <FormItem className="space-y-1.5 max-w-xl">
                <FormLabel htmlFor="new-connection-name">Connection Name *</FormLabel>
                <FormControl>
                  <Input
                    {...field}
                    id="new-connection-name"
                    name="connection_name"
                    placeholder={`Production ${spec.displayName}`}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />

          <SpecFormRenderer
            properties={spec.properties}
            values={formValues}
            fieldErrors={propertyFieldErrors}
            onChangeValue={(name, val) =>
              form.setValue(
                'properties',
                { ...form.getValues('properties'), [name]: val },
                {
                  shouldDirty: true,
                  shouldValidate: true,
                },
              )
            }
            tenantSlug={tenantSlug}
            baseUrl={baseUrl}
          />

          {!isIngress && isVerified && checkResult ? (
            <div className="flex items-center gap-2 rounded-xl border border-status-healthy-border bg-status-healthy-bg px-3.5 py-2.5 text-xs text-status-healthy-fg">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Pre-Flight Passed ({checkResult.status}):{' '}
                {checkResult.message ?? 'Connector credentials verified.'}
              </span>
            </div>
          ) : null}
        </FormSection>
      </form>
    </Form>
  );
}
