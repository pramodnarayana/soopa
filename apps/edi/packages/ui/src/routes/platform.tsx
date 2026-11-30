import { Button } from '@soopa/ui/components/ui/button';
import { createRoute, Link, Navigate, Outlet, useLocation } from '@tanstack/react-router';
import { ChevronRight, Clock, LayoutDashboard, LogOut, Network, Users } from 'lucide-react';
import type React from 'react';
import { useEffect, useRef } from 'react';
import { useAuth } from 'react-oidc-context';
import { useDashboardData } from '../features/dashboard/api/useDashboardData';
import { Route as rootRoute } from './__root';

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  id: 'app',
  component: AppWrapper,
});

export function AppWrapper() {
  return <AppLayout />;
}

function PlatformNavItem({
  icon: Icon,
  label,
  to,
}: {
  readonly icon: React.ComponentType<{ className?: string }>;
  readonly label: string;
  readonly to: string;
}) {
  const location = useLocation();
  const active = location.pathname === to || location.pathname.startsWith(`${to}/`);
  return (
    <Link
      to={to}
      className={`flex items-center gap-3 rounded-xl px-4 py-3 transition-all duration-200 group ${
        active
          ? 'bg-primary/10 font-semibold text-primary shadow-sm'
          : 'font-medium text-muted-foreground hover:bg-muted hover:text-foreground'
      }`}
    >
      <Icon
        className={`h-5 w-5 ${
          active
            ? 'text-primary'
            : 'text-muted-foreground transition-colors group-hover:text-foreground'
        }`}
      />
      <span>{label}</span>
      {active ? <ChevronRight className="ml-auto h-4 w-4 text-primary/70" /> : null}
    </Link>
  );
}

export function AppLayout() {
  const auth = useAuth();
  const redirectTriggered = useRef(false);
  const { data: userProfile, isLoading: isProfileLoading } = useDashboardData();

  useEffect(() => {
    if (!auth.isAuthenticated && !auth.isLoading && !redirectTriggered.current) {
      redirectTriggered.current = true;
      void auth.signinRedirect();
    }
  }, [auth.isAuthenticated, auth.isLoading, auth]);

  if (!auth.isAuthenticated && !auth.isLoading) {
    return null;
  }

  if (auth.isLoading || isProfileLoading) {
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

  if (userProfile && !userProfile.is_platform_admin) {
    return <Navigate to="/tenant/dashboard" replace />;
  }

  return (
    <div className="flex min-h-screen bg-muted/30 font-sans text-foreground">
      <aside className="fixed inset-y-0 z-50 flex w-72 flex-col border-r border-border bg-card">
        <div className="flex h-20 items-center border-b border-border px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-sm">
              <svg
                aria-hidden="true"
                xmlns="http://www.w3.org/2000/svg"
                width="20"
                height="20"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z" />
              </svg>
            </div>
            <h1 className="text-xl font-bold tracking-tight text-foreground">
              Soopa <span className="font-medium text-muted-foreground">Platform</span>
            </h1>
          </div>
        </div>

        <nav className="flex flex-1 flex-col gap-1.5 overflow-y-auto px-4 py-8">
          <div className="mb-2 mt-2 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Platform Control
          </div>
          <PlatformNavItem icon={LayoutDashboard} label="Overview" to="/platform/dashboard" />

          <div className="mb-2 mt-8 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            System Admin
          </div>
          <PlatformNavItem icon={Network} label="Tenants" to="/platform/tenants" />
          <PlatformNavItem icon={Users} label="Platform Users" to="/platform/users" />
          <PlatformNavItem icon={Clock} label="Scheduler" to="/platform/scheduler" />
        </nav>

        <div className="border-t border-border p-4">
          <div className="flex items-center gap-3 rounded-xl border border-border bg-muted/40 p-3 shadow-sm">
            <div className="flex h-10 w-10 items-center justify-center rounded-full border border-primary/20 bg-primary/10 font-bold text-primary">
              {auth.user?.profile.email?.charAt(0).toUpperCase() || 'P'}
            </div>
            <div className="flex-1 overflow-hidden">
              <p className="truncate text-sm font-medium text-foreground">
                {auth.user?.profile.email}
              </p>
              <p className="truncate text-xs text-muted-foreground">Platform Admin</p>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Sign out"
              onClick={() => void auth.signoutRedirect()}
              className="rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </div>
      </aside>

      <main className="ml-72 flex-1 bg-background">
        <div className="mx-auto max-w-[1400px] p-8 lg:p-12">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
