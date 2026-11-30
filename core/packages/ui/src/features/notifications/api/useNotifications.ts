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
import {
  HttpNotificationRepository,
  type InAppNotification,
  type NotificationRepositoryPort,
  NotificationSeverity,
  type NotificationSeverityValue,
} from './notificationRepository';

export type { InAppNotification, NotificationRepositoryPort, NotificationSeverityValue };
export { HttpNotificationRepository, NotificationSeverity };

export interface NotificationContext {
  readonly tenantId: string;
  readonly userId: string;
  readonly accessToken: string;
  readonly apiUrl: string;
  readonly httpClient?: HttpClientPort;
  readonly logger?: FrontendLoggerPort;
}

export const notificationKeys = {
  inApp: (tenantId: string, userId: string) => ['notifications', tenantId, userId] as const,
  markReadMutation: (tenantId: string, userId: string) =>
    ['notifications', tenantId, userId, 'mark-read'] as const,
};

export function setNotificationReadInCache(
  current: Result<InAppNotification[], ApiProblem> | undefined,
  ids: ReadonlySet<string>,
  isRead: boolean,
): Result<InAppNotification[], ApiProblem> | undefined {
  if (!current?.ok) return current;
  return ok(current.value.map((item) => (ids.has(item.id) ? { ...item, is_read: isRead } : item)));
}

function useNotificationWiring({
  tenantId,
  userId,
  accessToken,
  apiUrl,
  httpClient,
  logger,
}: NotificationContext): {
  readonly repo: NotificationRepositoryPort;
  readonly logger: FrontendLoggerPort;
} {
  const tokenRef = useRef(accessToken);
  useLayoutEffect(() => {
    tokenRef.current = accessToken;
  }, [accessToken]);

  return useMemo(() => {
    const resolvedLogger = (logger ?? new StructuredJsonLoggerAdapter()).bind({
      feature: 'notifications_inbox',
      tenant_id: tenantId,
      user_id: userId,
    });
    const resolvedClient =
      httpClient ??
      new FetchHttpClientAdapter({
        baseUrl: apiUrl,
        getToken: () => tokenRef.current,
        logger: resolvedLogger,
      });
    return {
      repo: new HttpNotificationRepository(resolvedClient, tenantId, userId),
      logger: resolvedLogger,
    };
  }, [apiUrl, httpClient, logger, tenantId, userId]);
}

export function useNotifications(
  ctx: NotificationContext,
): PlatformResultQueryView<InAppNotification[]> {
  const { repo } = useNotificationWiring(ctx);
  const query = useQuery({
    queryKey: notificationKeys.inApp(ctx.tenantId, ctx.userId),
    queryFn: async ({ signal }) => {
      if (!ctx.userId || !ctx.tenantId) {
        return ok<InAppNotification[]>([]);
      }
      return repo.listInApp(signal);
    },
    enabled: Boolean(ctx.userId && ctx.tenantId && ctx.accessToken),
  });
  return projectPlatformResultQuery(query);
}

export function useMarkNotificationAsRead(ctx: NotificationContext) {
  const { repo, logger } = useNotificationWiring(ctx);
  const queryClient = useQueryClient();
  const queryKey = notificationKeys.inApp(ctx.tenantId, ctx.userId);
  const mutationKey = notificationKeys.markReadMutation(ctx.tenantId, ctx.userId);

  return useMutation({
    mutationKey,
    mutationFn: async (notificationId: string) => {
      if (!ctx.userId || !ctx.tenantId) {
        return ok<void>(undefined);
      }
      return repo.markAsRead(notificationId);
    },
    onMutate: async (notificationId) => {
      await queryClient.cancelQueries({ queryKey });
      const cached = queryClient.getQueryData<Result<InAppNotification[], ApiProblem>>(queryKey);
      const previous = cached?.ok ? cached.value.find((n) => n.id === notificationId) : undefined;
      queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
        setNotificationReadInCache(current, new Set([notificationId]), true),
      );
      return { previous };
    },
    onSuccess: (result, notificationId, context) => {
      recordPlatformMutationOutcome(logger, 'notification.mark_read', result, {
        notification_id: notificationId,
      });
      const previous = context?.previous;
      if (!result.ok && previous) {
        queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
          setNotificationReadInCache(current, new Set([notificationId]), previous.is_read),
        );
      }
    },
    onError: (_err, notificationId, context) => {
      const previous = context?.previous;
      if (previous) {
        queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
          setNotificationReadInCache(current, new Set([notificationId]), previous.is_read),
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

export interface MarkAllReadOutcome {
  readonly succeededCount: number;
  readonly failedIds: readonly string[];
}

export function useMarkAllNotificationsAsRead(ctx: NotificationContext) {
  const { repo, logger } = useNotificationWiring(ctx);
  const queryClient = useQueryClient();
  const queryKey = notificationKeys.inApp(ctx.tenantId, ctx.userId);
  const mutationKey = notificationKeys.markReadMutation(ctx.tenantId, ctx.userId);

  return useMutation({
    mutationKey,
    mutationFn: async (unreadIds: readonly string[]): Promise<MarkAllReadOutcome> => {
      if (!ctx.userId || !ctx.tenantId || unreadIds.length === 0) {
        return { succeededCount: 0, failedIds: [] };
      }
      const results = await Promise.all(
        unreadIds.map(async (id) => ({ id, result: await repo.markAsRead(id) })),
      );
      const failedIds: string[] = [];
      let succeededCount = 0;
      for (const entry of results) {
        if (entry.result.ok) {
          succeededCount += 1;
        } else {
          failedIds.push(entry.id);
          recordPlatformMutationOutcome(logger, 'notification.mark_read', entry.result, {
            notification_id: entry.id,
          });
        }
      }
      return { succeededCount, failedIds };
    },
    onMutate: async (unreadIds) => {
      await queryClient.cancelQueries({ queryKey });
      const targetIds = new Set(unreadIds);
      queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
        setNotificationReadInCache(current, targetIds, true),
      );
      return { targetIds };
    },
    onSuccess: (outcome) => {
      if (outcome.failedIds.length > 0) {
        queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
          setNotificationReadInCache(current, new Set(outcome.failedIds), false),
        );
      }
    },
    onError: (_err, _variables, context) => {
      if (context?.targetIds) {
        queryClient.setQueryData<Result<InAppNotification[], ApiProblem>>(queryKey, (current) =>
          setNotificationReadInCache(current, context.targetIds, false),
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
