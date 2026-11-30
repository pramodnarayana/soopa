import { useQueryClient } from '@tanstack/react-query';
import { createFileRoute, Outlet } from '@tanstack/react-router';
import { useCallback, useLayoutEffect, useMemo, useRef } from 'react';
import { useAuth } from 'react-oidc-context';
import { EmailFirstLoginScreen } from '../components/auth/EmailFirstLoginScreen';
import { AuthorizationProvider } from '../contexts/AuthorizationContext';
import { UcpApiClientProvider } from '../contexts/UcpApiClientContext';
import { clearActiveAuthTarget } from '../lib/hrd';
import { createSingleflightUnauthorizedHandler } from '../lib/session-recovery';

export const Route = createFileRoute('/_authenticated')({
  component: AuthenticatedLayout,
});

function AuthenticatedLayout() {
  const auth = useAuth();
  const queryClient = useQueryClient();

  const authRef = useRef(auth);
  useLayoutEffect(() => {
    authRef.current = auth;
  }, [auth]);

  const recoverUnauthorized = useMemo(
    () =>
      createSingleflightUnauthorizedHandler({
        getCurrentToken: () => authRef.current.user?.access_token,
        attemptSilentRenew: async () => {
          const current = authRef.current;
          if (!current.user?.refresh_token) {
            return null;
          }
          const renewed = await current.signinSilent();
          return renewed?.access_token ?? null;
        },
        clearSession: async () => {
          queryClient.clear();
          await authRef.current.removeUser();
        },
      }),
    [queryClient],
  );

  const handleUnauthorized = useCallback(() => {
    void recoverUnauthorized();
  }, [recoverUnauthorized]);

  // Explicit user-initiated Sign Out: NEVER attempts silent renew (which would
  // re-authenticate a misconfigured account). Clears caches & HRD target first,
  // then ends the IdP session with guaranteed local eviction fallback.
  const handleSignOut = useCallback(() => {
    queryClient.clear();
    clearActiveAuthTarget();
    void authRef.current.signoutRedirect().catch(() => authRef.current.removeUser());
  }, [queryClient]);

  if (auth.isLoading) {
    return (
      <div className="flex h-screen items-center justify-center bg-background">
        <div className="flex flex-col items-center gap-6">
          <div className="h-12 w-12 animate-spin rounded-full border-4 border-muted border-t-primary" />
          <p className="animate-pulse font-medium tracking-wide text-muted-foreground">
            Authenticating Securely...
          </p>
        </div>
      </div>
    );
  }

  if (!auth.isAuthenticated) {
    return <EmailFirstLoginScreen />;
  }

  return (
    <UcpApiClientProvider
      token={auth.user?.access_token ?? null}
      onUnauthorized={handleUnauthorized}
      onSignOut={handleSignOut}
    >
      <AuthorizationProvider>
        <Outlet />
      </AuthorizationProvider>
    </UcpApiClientProvider>
  );
}
