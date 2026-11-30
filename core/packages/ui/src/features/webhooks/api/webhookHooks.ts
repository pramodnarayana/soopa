import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useLayoutEffect, useMemo, useRef } from 'react';
import {
  type ApiProblem,
  FetchHttpClientAdapter,
  type HttpClientPort,
  ok,
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  type Result,
  recordPlatformMutationOutcome,
} from '../../../network';
import { type FrontendLoggerPort, StructuredJsonLoggerAdapter } from '../../../observability';
import type { CreateWebhookPayload, UpdateWebhookPayload, Webhook } from '../types';
import { HttpWebhookRepository, type WebhookRepositoryPort } from './webhookRepository';

export type { WebhookRepositoryPort };
export { HttpWebhookRepository };

export interface WebhookHookConfig {
  readonly baseUrl: string;
  readonly tenantId: string;
  readonly token: string;
  readonly httpClient?: HttpClientPort;
  readonly logger?: FrontendLoggerPort;
}

export const webhookKeys = {
  all: (tenantId: string) => ['platform', 'webhooks', tenantId] as const,
  updateMutation: (tenantId: string) => ['platform', 'webhooks', tenantId, 'update'] as const,
};

export function updateWebhookInCache(
  current: Result<Webhook[], ApiProblem> | undefined,
  id: string,
  changes: Partial<Webhook>,
): Result<Webhook[], ApiProblem> | undefined {
  if (!current?.ok) return current;
  return ok(
    current.value.map((w) =>
      w.id === id
        ? {
            ...w,
            ...(changes.name !== undefined ? { name: changes.name } : {}),
            ...(changes.url !== undefined ? { url: changes.url } : {}),
            ...(changes.active !== undefined ? { active: changes.active } : {}),
          }
        : w,
    ),
  );
}

function useWebhookWiring({ baseUrl, tenantId, token, httpClient, logger }: WebhookHookConfig): {
  readonly repo: WebhookRepositoryPort;
  readonly logger: FrontendLoggerPort;
} {
  const tokenRef = useRef(token);
  useLayoutEffect(() => {
    tokenRef.current = token;
  }, [token]);

  return useMemo(() => {
    const resolvedLogger = (logger ?? new StructuredJsonLoggerAdapter()).bind({
      feature: 'webhooks',
      tenant_id: tenantId,
    });
    const resolvedClient =
      httpClient ??
      new FetchHttpClientAdapter({
        baseUrl,
        getToken: () => tokenRef.current,
        logger: resolvedLogger,
      });
    return {
      repo: new HttpWebhookRepository(resolvedClient, tenantId),
      logger: resolvedLogger,
    };
  }, [baseUrl, httpClient, logger, tenantId]);
}

export function useWebhooksQuery(config: WebhookHookConfig): PlatformResultQueryView<Webhook[]> {
  const { repo } = useWebhookWiring(config);
  const query = useQuery({
    queryKey: webhookKeys.all(config.tenantId),
    queryFn: ({ signal }) => repo.getAll(signal),
    enabled: Boolean(config.token && config.tenantId),
  });
  return projectPlatformResultQuery(query);
}

export function useCreateWebhookMutation(config: WebhookHookConfig) {
  const { repo, logger } = useWebhookWiring(config);
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateWebhookPayload) => repo.create(payload),
    onSuccess: (result) => {
      if (recordPlatformMutationOutcome(logger, 'webhook.create', result)) {
        void queryClient.invalidateQueries({ queryKey: webhookKeys.all(config.tenantId) });
      }
    },
  });
}

export function useUpdateWebhookMutation(config: WebhookHookConfig) {
  const { repo, logger } = useWebhookWiring(config);
  const queryClient = useQueryClient();
  const queryKey = webhookKeys.all(config.tenantId);
  const mutationKey = webhookKeys.updateMutation(config.tenantId);

  return useMutation({
    mutationKey,
    mutationFn: ({
      id,
      payload,
    }: {
      readonly id: string;
      readonly payload: UpdateWebhookPayload;
    }) => repo.update(id, payload),
    onMutate: async ({ id, payload }) => {
      await queryClient.cancelQueries({ queryKey });
      const cached = queryClient.getQueryData<Result<Webhook[], ApiProblem>>(queryKey);
      const previousItem = cached?.ok ? cached.value.find((w) => w.id === id) : undefined;
      queryClient.setQueryData<Result<Webhook[], ApiProblem>>(queryKey, (current) =>
        updateWebhookInCache(current, id, payload),
      );
      return { previousItem };
    },
    onSuccess: (result, variables, context) => {
      recordPlatformMutationOutcome(logger, 'webhook.update', result, {
        webhook_id: variables.id,
      });
      if (result.ok) {
        queryClient.setQueryData<Result<Webhook[], ApiProblem>>(queryKey, (current) =>
          updateWebhookInCache(current, variables.id, result.value),
        );
      } else if (context?.previousItem) {
        const previous = context.previousItem;
        const rollbackPatch: { name?: string; url?: string; active?: boolean } = {};
        if (variables.payload.name !== undefined) rollbackPatch.name = previous.name;
        if (variables.payload.url !== undefined) rollbackPatch.url = previous.url;
        if (variables.payload.active !== undefined) rollbackPatch.active = previous.active;
        queryClient.setQueryData<Result<Webhook[], ApiProblem>>(queryKey, (current) =>
          updateWebhookInCache(current, previous.id, rollbackPatch),
        );
      }
    },
    onError: (_err, variables, context) => {
      if (context?.previousItem) {
        const previous = context.previousItem;
        const rollbackPatch: { name?: string; url?: string; active?: boolean } = {};
        if (variables.payload.name !== undefined) rollbackPatch.name = previous.name;
        if (variables.payload.url !== undefined) rollbackPatch.url = previous.url;
        if (variables.payload.active !== undefined) rollbackPatch.active = previous.active;
        queryClient.setQueryData<Result<Webhook[], ApiProblem>>(queryKey, (current) =>
          updateWebhookInCache(current, previous.id, rollbackPatch),
        );
      }
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) <= 1) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });
}

export function useDeleteWebhookMutation(config: WebhookHookConfig) {
  const { repo, logger } = useWebhookWiring(config);
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => repo.delete(id),
    onSuccess: (result, id) => {
      if (recordPlatformMutationOutcome(logger, 'webhook.delete', result, { webhook_id: id })) {
        void queryClient.invalidateQueries({ queryKey: webhookKeys.all(config.tenantId) });
      }
    },
  });
}
