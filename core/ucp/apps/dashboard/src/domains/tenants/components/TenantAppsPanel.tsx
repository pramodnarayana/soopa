import { Alert, AlertDescription, AlertTitle } from '@soopa/ui/components/ui/alert';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@soopa/ui/components/ui/card';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { AlertCircle, Box, CheckCircle2, Loader2, RefreshCw } from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useSubscribeTenant, useUnsubscribeTenant } from '@/domains/apps/api/mutations';
import { type App, useGetApps, useGetTenantSubscriptions } from '@/domains/apps/api/queries';
import {
  isPlatformSentinelTenant,
  PLATFORM_ADMIN_CAPABILITY,
} from '@/domains/platform/utils/platformFormatters';
import { useCapabilities } from '@/hooks/useCapabilities';

type PendingAppAction = 'subscribing' | 'unsubscribing';

export interface TenantAppsPanelProps {
  readonly tenantId: string;
  readonly tenantName: string;
  readonly isTenantActive?: boolean;
}

function AppsLoadingSkeleton() {
  return (
    <div
      className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"
      aria-busy="true"
      aria-label="Loading applications"
    >
      {Array.from({ length: 3 }, (_, idx) => (
        <div key={idx} className="space-y-4 rounded-lg border border-border bg-card p-5">
          <div className="flex items-start justify-between gap-3">
            <Skeleton className="h-9 w-9 rounded-lg" />
            <Skeleton className="h-5 w-16 rounded-full" />
          </div>
          <div className="space-y-2">
            <Skeleton className="h-4 w-32" />
            <Skeleton className="h-3 w-full" />
            <Skeleton className="h-3 w-2/3" />
          </div>
          <Skeleton className="h-8 w-full rounded-md" />
        </div>
      ))}
    </div>
  );
}

export function TenantAppsPanel({
  tenantId,
  tenantName,
  isTenantActive = true,
}: TenantAppsPanelProps) {
  const sectionHeadingId = useId();
  const { hasCapability } = useCapabilities();
  const canManageSubscriptions =
    hasCapability(PLATFORM_ADMIN_CAPABILITY) && !isPlatformSentinelTenant({ id: tenantId });

  const {
    data: apps = [],
    isLoading: appsLoading,
    error: appsError,
    refetch: refetchApps,
  } = useGetApps();
  const {
    data: subscriptions = [],
    isLoading: subsLoading,
    error: subsError,
    refetch: refetchSubs,
  } = useGetTenantSubscriptions(tenantId);

  const subscribeMutation = useSubscribeTenant();
  const unsubscribeMutation = useUnsubscribeTenant();

  const [pendingActions, setPendingActions] = useState<ReadonlyMap<string, PendingAppAction>>(
    () => new Map(),
  );
  const [unsubscribeTarget, setUnsubscribeTarget] = useState<App | null>(null);
  const [unsubscribeError, setUnsubscribeError] = useState<string | null>(null);

  const activeAppIds = useMemo(() => {
    const set = new Set<string>();
    for (const sub of subscriptions) {
      if (sub.status === 'active') {
        set.add(sub.appId);
      }
    }
    return set;
  }, [subscriptions]);

  const setAppPending = (appId: string, action: PendingAppAction | null) => {
    setPendingActions((prev) => {
      const next = new Map(prev);
      if (action === null) {
        next.delete(appId);
      } else {
        next.set(appId, action);
      }
      return next;
    });
  };

  const handleSubscribe = (app: App) => {
    setAppPending(app.id, 'subscribing');
    subscribeMutation.mutate(
      { tenantId, appId: app.id },
      {
        onSuccess: () => {
          toast.success(`Subscribed "${tenantName}" to ${app.name}`);
        },
        onError: (err: Error) => {
          toast.error(err.message || `Failed to subscribe to ${app.name}`);
        },
        onSettled: () => {
          setAppPending(app.id, null);
        },
      },
    );
  };

  const handleConfirmUnsubscribe = () => {
    if (!unsubscribeTarget) return;
    const target = unsubscribeTarget;
    setAppPending(target.id, 'unsubscribing');
    setUnsubscribeError(null);
    unsubscribeMutation.mutate(
      { tenantId, appId: target.id },
      {
        onSuccess: () => {
          toast.success(`Unsubscribed "${tenantName}" from ${target.name}`);
          setUnsubscribeTarget(null);
        },
        onError: (err: Error) => {
          const message = err.message || `Failed to unsubscribe from ${target.name}`;
          setUnsubscribeError(message);
          toast.error(message);
        },
        onSettled: () => {
          setAppPending(target.id, null);
        },
      },
    );
  };

  const combinedError = appsError ?? subsError;
  const isTargetUnsubscribing =
    unsubscribeTarget !== null && pendingActions.get(unsubscribeTarget.id) === 'unsubscribing';

  return (
    <section aria-labelledby={sectionHeadingId} className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2
            id={sectionHeadingId}
            className="text-sm font-semibold tracking-tight text-foreground"
          >
            Application Subscriptions
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {appsLoading || subsLoading
              ? 'Loading application catalog...'
              : `${activeAppIds.size} of ${apps.length} ${apps.length === 1 ? 'application' : 'applications'} active for ${tenantName}.`}
          </p>
        </div>
      </div>

      {combinedError ? (
        <Alert variant="destructive">
          <AlertCircle aria-hidden="true" className="h-4 w-4" />
          <AlertTitle>Unable to load applications</AlertTitle>
          <AlertDescription className="mt-1 flex flex-wrap items-center justify-between gap-3">
            <span>
              {combinedError instanceof Error
                ? combinedError.message
                : 'An unexpected error occurred while loading tenant subscriptions.'}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 gap-1.5 text-xs"
              onClick={() => {
                void refetchApps();
                void refetchSubs();
              }}
            >
              <RefreshCw aria-hidden="true" className="h-3 w-3" />
              Try Again
            </Button>
          </AlertDescription>
        </Alert>
      ) : appsLoading || subsLoading ? (
        <AppsLoadingSkeleton />
      ) : apps.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-lg border border-border bg-card px-6 py-12 text-center">
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-lg bg-muted text-muted-foreground">
            <Box aria-hidden="true" className="h-5 w-5" />
          </div>
          <p className="text-sm font-medium text-foreground">No applications registered</p>
          <p className="mt-1 text-xs text-muted-foreground">
            Applications registered on the Soopa Control Plane will appear here for tenant
            provisioning.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {apps.map((app) => {
            const isSubscribed = activeAppIds.has(app.id);
            const pendingAction = pendingActions.get(app.id) ?? null;
            const isSubscribing = pendingAction === 'subscribing';
            const isUnsubscribing = pendingAction === 'unsubscribing';

            return (
              <Card
                key={app.id}
                className={`flex flex-col justify-between transition-colors ${
                  isSubscribed ? 'border-foreground/20' : 'border-border'
                }`}
              >
                <CardHeader className="gap-3">
                  <div className="flex items-center gap-3">
                    <div
                      className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${
                        isSubscribed
                          ? 'border-primary/20 bg-primary/10 text-primary'
                          : 'border-border bg-muted text-muted-foreground'
                      }`}
                    >
                      <Box aria-hidden="true" className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <CardTitle className="truncate text-sm font-semibold">{app.name}</CardTitle>
                      <code className="mt-1 inline-block rounded border border-border/70 bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] uppercase text-muted-foreground">
                        {app.slug}
                      </code>
                    </div>
                  </div>
                  <CardAction>
                    {isSubscribed ? (
                      <Badge
                        variant="outline"
                        className="gap-1 border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[11px] font-medium text-[var(--status-healthy-fg)]"
                      >
                        <CheckCircle2 aria-hidden="true" className="h-3 w-3" />
                        Active
                      </Badge>
                    ) : (
                      <Badge
                        variant="outline"
                        className="text-[11px] font-normal text-muted-foreground"
                      >
                        Available
                      </Badge>
                    )}
                  </CardAction>
                  <CardDescription className="col-span-full pt-1 text-xs leading-relaxed">
                    {app.description || 'Enterprise platform application module.'}
                  </CardDescription>
                </CardHeader>

                {canManageSubscriptions ? (
                  <CardFooter className="border-t border-border/60 pt-4">
                    {isSubscribed ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="w-full text-destructive hover:bg-destructive/10 hover:text-destructive"
                        disabled={pendingAction !== null}
                        onClick={() => {
                          setUnsubscribeError(null);
                          setUnsubscribeTarget(app);
                        }}
                      >
                        {isUnsubscribing ? (
                          <>
                            <Loader2
                              aria-hidden="true"
                              className="mr-1.5 h-3.5 w-3.5 animate-spin"
                            />
                            Unsubscribing...
                          </>
                        ) : (
                          'Unsubscribe'
                        )}
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        className="w-full"
                        disabled={pendingAction !== null || !isTenantActive}
                        title={
                          !isTenantActive
                            ? 'Activate this tenant before subscribing to applications'
                            : undefined
                        }
                        onClick={() => handleSubscribe(app)}
                      >
                        {isSubscribing ? (
                          <>
                            <Loader2
                              aria-hidden="true"
                              className="mr-1.5 h-3.5 w-3.5 animate-spin"
                            />
                            Subscribing...
                          </>
                        ) : !isTenantActive ? (
                          'Tenant Inactive'
                        ) : (
                          'Subscribe'
                        )}
                      </Button>
                    )}
                  </CardFooter>
                ) : null}
              </Card>
            );
          })}
        </div>
      )}

      <ConfirmActionDialog
        open={unsubscribeTarget !== null}
        onOpenChange={(isOpen) => {
          if (!isOpen) {
            setUnsubscribeTarget(null);
            setUnsubscribeError(null);
          }
        }}
        title={`Unsubscribe from ${unsubscribeTarget?.name ?? ''}?`}
        description={`Removing "${unsubscribeTarget?.name ?? ''}" revokes access to this application and its capabilities for ${tenantName}.`}
        confirmLabel="Unsubscribe"
        pendingLabel="Unsubscribing..."
        isPending={isTargetUnsubscribing}
        errorMessage={unsubscribeError}
        onConfirm={handleConfirmUnsubscribe}
      />
    </section>
  );
}
