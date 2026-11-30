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
import type {
  ApiToken,
  ApiTokenScopeOption,
  CreateApiTokenPayload,
  UpdateApiTokenPayload,
} from '../types';
import { type ApiTokenRepositoryPort, HttpApiTokenRepository } from './apiTokenRepository';

export type { ApiTokenRepositoryPort };
export { HttpApiTokenRepository };

export interface ApiTokenHookConfig {
  readonly baseUrl: string;
  readonly tenantId: string;
  readonly token: string;
  readonly httpClient?: HttpClientPort;
  readonly logger?: FrontendLoggerPort;
}

export const apiTokenKeys = {
  all: (tenantId: string) => ['platform', 'api-tokens', tenantId] as const,
  scopes: (tenantId: string) => ['platform', 'api-tokens', tenantId, 'scopes'] as const,
  updateMutation: (tenantId: string) => ['platform', 'api-tokens', tenantId, 'update'] as const,
};

export function updateApiTokenInCache(
  current: Result<ApiToken[], ApiProblem> | undefined,
  id: string,
  changes: UpdateApiTokenPayload,
): Result<ApiToken[], ApiProblem> | undefined {
  if (!current?.ok) return current;
  return ok(
    current.value.map((token) =>
      token.id === id
        ? {
            ...token,
            ...(changes.name !== undefined ? { name: changes.name } : {}),
            ...(changes.active !== undefined ? { active: changes.active } : {}),
            ...(changes.scopes !== undefined ? { scopes: [...changes.scopes] } : {}),
          }
        : token,
    ),
  );
}

function useApiTokenWiring({ baseUrl, tenantId, token, httpClient, logger }: ApiTokenHookConfig): {
  readonly repo: ApiTokenRepositoryPort;
  readonly logger: FrontendLoggerPort;
} {
  const tokenRef = useRef(token);
  useLayoutEffect(() => {
    tokenRef.current = token;
  }, [token]);

  return useMemo(() => {
    const resolvedLogger = (logger ?? new StructuredJsonLoggerAdapter()).bind({
      feature: 'api_tokens',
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
      repo: new HttpApiTokenRepository(resolvedClient, tenantId),
      logger: resolvedLogger,
    };
  }, [baseUrl, httpClient, logger, tenantId]);
}

export function useApiTokensQuery(config: ApiTokenHookConfig): PlatformResultQueryView<ApiToken[]> {
  const { repo } = useApiTokenWiring(config);
  const query = useQuery({
    queryKey: apiTokenKeys.all(config.tenantId),
    queryFn: ({ signal }) => repo.getAll(signal),
    enabled: Boolean(config.token && config.tenantId),
  });
  return projectPlatformResultQuery(query);
}

export function useApiTokenScopesQuery(
  config: ApiTokenHookConfig,
): PlatformResultQueryView<ApiTokenScopeOption[]> {
  const { repo } = useApiTokenWiring(config);
  const query = useQuery({
    queryKey: apiTokenKeys.scopes(config.tenantId),
    queryFn: ({ signal }) => repo.getGrantableScopes(signal),
    enabled: Boolean(config.token && config.tenantId),
    staleTime: 5 * 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useCreateApiTokenMutation(config: ApiTokenHookConfig) {
  const { repo, logger } = useApiTokenWiring(config);
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateApiTokenPayload) => repo.create(payload),
    onSuccess: (result) => {
      if (recordPlatformMutationOutcome(logger, 'api_token.create', result)) {
        void queryClient.invalidateQueries({ queryKey: apiTokenKeys.all(config.tenantId) });
      }
    },
  });
}

export function useUpdateApiTokenMutation(config: ApiTokenHookConfig) {
  const { repo, logger } = useApiTokenWiring(config);
  const queryClient = useQueryClient();
  const queryKey = apiTokenKeys.all(config.tenantId);
  const mutationKey = apiTokenKeys.updateMutation(config.tenantId);

  return useMutation({
    mutationKey,
    mutationFn: ({ id, data }: { readonly id: string; readonly data: UpdateApiTokenPayload }) =>
      repo.update(id, data),
    onMutate: async ({ id, data }) => {
      await queryClient.cancelQueries({ queryKey });
      const cached = queryClient.getQueryData<Result<ApiToken[], ApiProblem>>(queryKey);
      const previousItem = cached?.ok ? cached.value.find((t) => t.id === id) : undefined;
      queryClient.setQueryData<Result<ApiToken[], ApiProblem>>(queryKey, (current) =>
        updateApiTokenInCache(current, id, data),
      );
      return { previousItem };
    },
    onSuccess: (result, variables, context) => {
      const succeeded = recordPlatformMutationOutcome(logger, 'api_token.update', result, {
        token_id: variables.id,
      });
      if (!succeeded && context?.previousItem) {
        const previous = context.previousItem;
        const rollbackPatch: { name?: string; active?: boolean; scopes?: string[] } = {};
        if (variables.data.name !== undefined) rollbackPatch.name = previous.name;
        if (variables.data.active !== undefined) rollbackPatch.active = previous.active;
        if (variables.data.scopes !== undefined) rollbackPatch.scopes = [...previous.scopes];
        queryClient.setQueryData<Result<ApiToken[], ApiProblem>>(queryKey, (current) =>
          updateApiTokenInCache(current, previous.id, rollbackPatch),
        );
      }
    },
    onError: (_err, variables, context) => {
      if (context?.previousItem) {
        const previous = context.previousItem;
        const rollbackPatch: { name?: string; active?: boolean; scopes?: string[] } = {};
        if (variables.data.name !== undefined) rollbackPatch.name = previous.name;
        if (variables.data.active !== undefined) rollbackPatch.active = previous.active;
        if (variables.data.scopes !== undefined) rollbackPatch.scopes = [...previous.scopes];
        queryClient.setQueryData<Result<ApiToken[], ApiProblem>>(queryKey, (current) =>
          updateApiTokenInCache(current, previous.id, rollbackPatch),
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

export function useDeleteApiTokenMutation(config: ApiTokenHookConfig) {
  const { repo, logger } = useApiTokenWiring(config);
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => repo.delete(id),
    onSuccess: (result, id) => {
      if (recordPlatformMutationOutcome(logger, 'api_token.delete', result, { token_id: id })) {
        void queryClient.invalidateQueries({ queryKey: apiTokenKeys.all(config.tenantId) });
      }
    },
  });
}
