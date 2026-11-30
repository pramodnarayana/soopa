import { NotificationBell } from '@soopa/ui';
import { Button } from '@soopa/ui/components/ui/button';
import { createRoute, Link, Navigate, Outlet, useLocation } from '@tanstack/react-router';
import {
  Activity,
  ChevronDown,
  ChevronRight,
  LogOut,
  Network,
  Server,
  Settings,
  Terminal,
  Users,
  Wrench,
} from 'lucide-react';
import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { useAuth } from 'react-oidc-context';
import { useTenantId } from '../contexts/TenantContext';
import { useDashboardData } from '../features/dashboard/api/useDashboardData';
import { useAuthMe } from '../hooks/useAuthMe';
import { Route as rootRoute } from './__root';

export const Route = createRoute({
  getParentRoute: () => rootRoute,
  path: '/tenant',
  component: AppWrapper,
});

export function AppWrapper() {
  return <AppLayout />;
}

const NavItem = ({
  icon: Icon,
  label,
  to,
  indent = false,
}: {
  readonly icon: React.ComponentType<{ className?: string }>;
  readonly label: string;
  readonly to: string;
  readonly indent?: boolean;
}) => {
  const location = useLocation();
  const active = location.pathname.startsWith(to);
  return (
    <Link
      to={to}
      className={`flex items-center gap-3 rounded-xl py-3 transition-all duration-200 group ${
        indent ? 'pl-11 pr-4' : 'px-4'
      } ${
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
};

const NavGroup = ({
  icon: Icon,
  label,
  children,
  defaultExpanded = true,
}: {
  readonly icon: React.ComponentType<{ className?: string }>;
  readonly label: string;
  readonly children: React.ReactNode;
  readonly defaultExpanded?: boolean;
}) => {
  const [expanded, setExpanded] = useState(defaultExpanded);
  return (
    <div className="flex flex-col gap-1">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
        className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left font-medium text-muted-foreground transition-all duration-200 group hover:bg-muted hover:text-foreground"
      >
        <Icon className="h-5 w-5 text-muted-foreground transition-colors group-hover:text-foreground" />
        <span className="flex-1">{label}</span>
        <ChevronDown
          className={`h-4 w-4 text-muted-foreground transition-transform duration-200 ${
            expanded ? 'rotate-180' : ''
          }`}
        />
      </button>
      {expanded ? <div className="flex flex-col gap-1">{children}</div> : null}
    </div>
  );
};

export function AppLayout() {
  const auth = useAuth();
  const tenantId = useTenantId();
  const redirectTriggered = useRef(false);
  const { data: userProfile, isLoading: isProfileLoading } = useDashboardData();
  const { data: authMe } = useAuthMe();
  const canonicalUserId = authMe?.subject ?? '';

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

  if (userProfile?.is_platform_admin) {
    return <Navigate to="/platform/dashboard" replace />;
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
              Soopa <span className="font-medium text-muted-foreground">EDI</span>
            </h1>
          </div>
        </div>

        <nav className="flex flex-1 flex-col gap-1.5 overflow-y-auto px-4 py-8">
          <div className="mb-2 mt-2 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Platform
          </div>

          <NavItem icon={Activity} label="Transactions" to="/tenant/transactions" />
          <NavItem icon={Users} label="Trading Partners" to="/tenant/partners" />
          <NavItem icon={Server} label="My AS2 Profile" to="/tenant/as2-profile" />

          <div className="mb-2 mt-6 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Tools
          </div>
          <NavItem icon={Wrench} label="EDI Tools" to="/tenant/edi_tool" />

          <div className="mb-2 mt-8 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Settings
          </div>
          <NavGroup icon={Terminal} label="Developers">
            <NavItem icon={Network} label="Webhooks" to="/tenant/webhooks" indent={true} />
            <NavItem icon={Settings} label="API Access" to="/tenant/developers" indent={true} />
          </NavGroup>

          <div className="mb-2 mt-8 px-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Organization
          </div>
          <NavItem icon={Users} label="Members" to="/tenant/users" />
        </nav>

        <div className="border-t border-border p-4">
          <div className="flex items-center gap-3 rounded-xl border border-border bg-muted/40 p-3 shadow-sm">
            <div className="flex h-10 w-10 items-center justify-center rounded-full border border-primary/20 bg-primary/10 font-bold text-primary">
              {auth.user?.profile.email?.charAt(0).toUpperCase() || 'U'}
            </div>
            <div className="flex-1 overflow-hidden">
              <p className="truncate text-sm font-medium text-foreground">
                {auth.user?.profile.email}
              </p>
              <p className="truncate text-xs text-muted-foreground">Administrator</p>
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

      <main className="ml-72 flex min-h-screen flex-1 flex-col bg-background">
        <header className="sticky top-0 z-40 flex h-20 items-center justify-end border-b border-border bg-card/80 px-8 shadow-sm backdrop-blur-md">
          {tenantId && canonicalUserId && auth.user?.access_token ? (
            <NotificationBell
              tenantId={tenantId}
              userId={canonicalUserId}
              accessToken={auth.user.access_token}
              apiUrl="/api/v1/notifications"
            />
          ) : null}
        </header>
        <div className="mx-auto w-full max-w-[1400px] flex-1 p-8 lg:p-12">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
