import { createContext, type ReactNode, useContext, useEffect } from 'react';
import { useAuthUser } from '../hooks/useAuthUser';
import { ApiClientError } from '../lib/api-client';
import { useOnSignOut, useOnUnauthorized } from './UcpApiClientContext';

export interface AuthorizationContextValue {
  capabilities: string[];
  isPlatformAdmin: boolean;
  subscribedApps: string[];
  mfaVerified: boolean;
}

export const AuthorizationContext = createContext<AuthorizationContextValue | null>(null);

export function useAuthorizationContext(): AuthorizationContextValue {
  const ctx = useContext(AuthorizationContext);
  if (!ctx) {
    throw new Error(
      'useAuthorizationContext must be used inside <AuthorizationProvider>. ' +
        'Ensure this component is rendered within the authenticated layout.',
    );
  }
  return ctx;
}

export function AuthorizationProvider({ children }: { children: ReactNode }) {
  const onUnauthorized = useOnUnauthorized();
  const onSignOut = useOnSignOut();
  const { data: authUser, isLoading, isError, error } = useAuthUser();

  const isUnauthorized =
    authUser?.authenticated === false ||
    (isError && error instanceof ApiClientError && error.status === 401);

  // Delegate unauthorized / stale-token responses to the shared singleflight session
  // recovery coordinator (clears queryClient + evicts stale OIDC user cleanly to login).
  useEffect(() => {
    if (isUnauthorized) {
      onUnauthorized?.();
    }
  }, [isUnauthorized, onUnauthorized]);

  if (isLoading || isUnauthorized) {
    return (
      <div className="flex h-screen items-center justify-center bg-background">
        <div className="flex flex-col items-center gap-6">
          <div className="h-12 w-12 animate-spin rounded-full border-4 border-muted border-t-primary" />
          <p className="animate-pulse font-medium tracking-wide text-muted-foreground">
            {isUnauthorized ? 'Session expired — redirecting to sign in...' : 'Authorizing...'}
          </p>
        </div>
      </div>
    );
  }

  // Handle non-401 backend errors (e.g. 503 PDP unavailable or network failure)
  if (isError) {
    return (
      <div className="flex h-screen items-center justify-center bg-background">
        <div role="alert" className="flex max-w-md flex-col items-center gap-6 text-center">
          <div className="flex h-16 w-16 items-center justify-center rounded-full bg-destructive/10">
            <span className="text-2xl text-destructive">!</span>
          </div>
          <div>
            <h2 className="mb-2 text-xl font-semibold text-foreground">Authorization Failed</h2>
            <p className="text-muted-foreground">
              Unable to verify your authorization. Please try refreshing the page or signing in
              again.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded-md bg-primary px-4 py-2 text-primary-foreground transition-colors hover:bg-primary/90"
            >
              Retry
            </button>
            <button
              type="button"
              onClick={() => onSignOut?.()}
              className="rounded-md border border-border px-4 py-2 text-foreground transition-colors hover:bg-muted"
            >
              Sign Out
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Single authoritative frontend perimeter gate for backend-reported account configuration
  // errors (e.g. IDENTITY_NOT_LINKED, NO_TENANT_ACCESS). Blocks <Outlet /> before any
  // route redirect (such as misrouting a broken platform admin to /tenant) can occur.
  if (authUser?.errorCode) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-muted/40">
        <div
          role="alert"
          className="max-w-md rounded-lg border border-border bg-card p-6 shadow-xs"
        >
          <h1 className="mb-2 text-lg font-semibold text-foreground">
            Account Configuration Error
          </h1>
          <p className="mb-2 inline-block rounded bg-destructive/10 px-2 py-0.5 font-mono text-xs font-medium text-destructive">
            {authUser.errorCode}
          </p>
          <p className="mb-4 text-sm text-muted-foreground">
            {authUser.errorMessage ??
              'Your account is not properly configured. Please contact your administrator.'}
          </p>
          <button
            type="button"
            onClick={() => onSignOut?.()}
            className="inline-flex h-9 items-center justify-center rounded-md bg-primary px-3.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
          >
            Sign Out
          </button>
        </div>
      </div>
    );
  }

  const capabilities = authUser?.capabilities ?? [];
  const isPlatformAdmin = authUser?.isPlatformAdmin ?? false;
  const subscribedApps = authUser?.subscribedApps ?? [];
  const mfaVerified = authUser?.mfaVerified ?? false;

  return (
    <AuthorizationContext.Provider
      value={{
        capabilities,
        isPlatformAdmin,
        subscribedApps,
        mfaVerified,
      }}
    >
      {children}
    </AuthorizationContext.Provider>
  );
}
