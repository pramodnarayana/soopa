import { Button } from '@soopa/ui/components/ui/button';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import {
  ArrowDownLeft,
  ArrowUpRight,
  Building2,
  Cable,
  FileCode2,
  PauseCircle,
  RefreshCw,
  Settings,
} from 'lucide-react';
import type React from 'react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useEdiEnvelopesQuery } from '../../edi_envelopes/api/ediEnvelopesApi';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import { useInboundRoutesQuery } from '../../routes/api/inboundRouteHooks';
import { useOutboundRoutesQuery } from '../../routes/api/outboundRouteHooks';
import {
  useTradingPartnersQuery,
  useUpdateTradingPartnerMutation,
} from '../api/tradingPartnerHooks';
import type { TradingPartner } from '../types';
import { PartnerActiveSwitch } from './PartnerTablePrimitives';

export type PartnerWorkspaceTab =
  | 'accounts'
  | 'connections'
  | 'inbound'
  | 'outbound'
  | 'envelopes'
  | 'settings';

interface UnderlineIndicator {
  readonly left: number;
  readonly width: number;
  readonly ready: boolean;
}

export interface PartnerWorkspaceShellProps {
  readonly partnerId: string;
  readonly activeTab: PartnerWorkspaceTab;
  readonly onBack: () => void;
  readonly onSelectTab: (tab: PartnerWorkspaceTab) => void;
  readonly children: React.ReactNode;
}

export function PartnerWorkspaceShell({
  partnerId,
  activeTab,
  onBack,
  onSelectTab,
  children,
}: PartnerWorkspaceShellProps) {
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();

  const partner = useMemo(
    () => partners.find((p) => p.id === partnerId) ?? null,
    [partners, partnerId],
  );

  if (isLoading) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Trading Partner"
          backButton={{ label: 'Trading Partners', onClick: onBack }}
        />
        <div className="flex items-center gap-7 border-b border-border pb-3">
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-24 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
        </div>
        <Skeleton className="h-64 rounded-lg" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Trading Partner"
          backButton={{ label: 'Trading Partners', onClick: onBack }}
        />
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive"
        >
          <span>{error.message}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!partner) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Trading Partner"
          backButton={{ label: 'Trading Partners', onClick: onBack }}
        />
        <div className="space-y-3 rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm font-medium text-foreground">Trading partner not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  return (
    <PartnerWorkspaceShellInner
      partner={partner}
      activeTab={activeTab}
      onBack={onBack}
      onSelectTab={onSelectTab}
    >
      {children}
    </PartnerWorkspaceShellInner>
  );
}

function PartnerWorkspaceShellInner({
  partner,
  activeTab,
  onBack,
  onSelectTab,
  children,
}: {
  readonly partner: TradingPartner;
  readonly activeTab: PartnerWorkspaceTab;
  readonly onBack: () => void;
  readonly onSelectTab: (tab: PartnerWorkspaceTab) => void;
  readonly children: React.ReactNode;
}) {
  const { toast } = useToast();
  const updatePartner = useUpdateTradingPartnerMutation();
  const { data: partnerAccounts = [] } = usePartnerAccountsQuery(partner.id);
  const { data: allInbound = [] } = useInboundRoutesQuery();
  const { data: allOutbound = [] } = useOutboundRoutesQuery();
  const { data: envelopes = [] } = useEdiEnvelopesQuery(partner.id);

  const inboundCount = useMemo(
    () => allInbound.filter((r) => r.trading_partner_id === partner.id).length,
    [allInbound, partner.id],
  );
  const outboundCount = useMemo(
    () => allOutbound.filter((r) => r.trading_partner_id === partner.id).length,
    [allOutbound, partner.id],
  );
  const totalConnections = partner.as2_connections.length + partner.sftp_connections.length;

  const tabListRef = useRef<HTMLDivElement | null>(null);
  const tabTriggerRefs = useRef<Record<PartnerWorkspaceTab, HTMLButtonElement | null>>({
    accounts: null,
    connections: null,
    inbound: null,
    outbound: null,
    envelopes: null,
    settings: null,
  });
  const [indicator, setIndicator] = useState<UnderlineIndicator>({
    left: 0,
    width: 0,
    ready: false,
  });

  const measureIndicator = useCallback(() => {
    const activeEl = tabTriggerRefs.current[activeTab];
    if (!activeEl) return;
    setIndicator({
      left: activeEl.offsetLeft,
      width: activeEl.offsetWidth,
      ready: true,
    });
  }, [activeTab]);

  useLayoutEffect(() => {
    measureIndicator();
  }, [
    measureIndicator,
    partnerAccounts.length,
    totalConnections,
    inboundCount,
    outboundCount,
    envelopes.length,
  ]);

  useEffect(() => {
    const listEl = tabListRef.current;
    if (!listEl || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => measureIndicator());
    observer.observe(listEl);
    return () => observer.disconnect();
  }, [measureIndicator]);

  const summaryParts = [
    partner.as2_connections[0] ? `AS2 · ${partner.as2_connections[0].remote_as2_id}` : null,
    !partner.as2_connections[0] && partner.sftp_connections[0]
      ? `SFTP · ${partner.sftp_connections[0].host}`
      : null,
    `${partnerAccounts.length} ${partnerAccounts.length === 1 ? 'account' : 'accounts'}`,
    `${inboundCount} inbound`,
    `${outboundCount} outbound`,
    `${envelopes.length} ${envelopes.length === 1 ? 'envelope' : 'envelopes'}`,
  ].filter(Boolean);

  const tabs: readonly {
    readonly id: PartnerWorkspaceTab;
    readonly label: string;
    readonly count?: number;
    readonly icon: React.ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
  }[] = [
    { id: 'accounts', label: 'Accounts', count: partnerAccounts.length, icon: Building2 },
    { id: 'connections', label: 'Connections', count: totalConnections, icon: Cable },
    { id: 'inbound', label: 'Inbound', count: inboundCount, icon: ArrowDownLeft },
    { id: 'outbound', label: 'Outbound', count: outboundCount, icon: ArrowUpRight },
    { id: 'envelopes', label: 'Envelopes', count: envelopes.length, icon: FileCode2 },
    { id: 'settings', label: 'Settings', icon: Settings },
  ];

  return (
    <div className="flex flex-col gap-6 pb-12">
      <PageHeader
        title={partner.name}
        description={summaryParts.join(' · ')}
        backButton={{ label: 'Trading Partners', onClick: onBack }}
        actions={
          <div className="rounded-full border border-border bg-card px-3 py-1">
            <PartnerActiveSwitch partner={partner} />
          </div>
        }
      />

      {partner.status === 'INACTIVE' ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-2.5 text-xs text-[var(--status-warning-fg)]"
        >
          <div className="flex items-center gap-2">
            <PauseCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>
              <strong className="font-medium">Partner paused:</strong> all inbound AS2 and outbound
              EDI traffic is blocked regardless of individual connection or route status.
            </span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={updatePartner.isPending}
            className="h-7 border-[var(--status-warning-border)] bg-background/80 px-2.5 text-xs text-foreground hover:bg-background"
            onClick={() => {
              updatePartner.mutate(
                { partnerId: partner.id, payload: { status: 'ACTIVE' } },
                {
                  onSuccess: () => {
                    toast({ title: `${partner.name} activated`, variant: 'success' });
                  },
                  onError: (err) => {
                    toast({
                      title: 'Activation failed',
                      description: err instanceof Error ? err.message : String(err),
                      variant: 'destructive',
                    });
                  },
                },
              );
            }}
          >
            Activate Partner
          </Button>
        </div>
      ) : null}

      <nav
        ref={tabListRef}
        aria-label="Trading partner sections"
        className="relative flex w-full items-center justify-start gap-7 overflow-x-auto border-b border-border"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabTriggerRefs.current[tab.id] = el;
              }}
              type="button"
              aria-current={isActive ? 'page' : undefined}
              onClick={() => onSelectTab(tab.id)}
              className={`relative flex shrink-0 items-center gap-2 px-0.5 pt-1 pb-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                isActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon aria-hidden={true} className="h-4 w-4" />
              <span>{tab.label}</span>
              {tab.count !== undefined ? (
                <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}

        <span
          aria-hidden="true"
          style={{
            transform: `translateX(${indicator.left}px)`,
            width: `${indicator.width}px`,
          }}
          className={`pointer-events-none absolute -bottom-px left-0 h-0.5 rounded-full bg-foreground transition-[transform,width] duration-200 ease-out motion-reduce:transition-none ${
            indicator.ready ? 'opacity-100' : 'opacity-0'
          }`}
        />
      </nav>

      <div>{children}</div>
    </div>
  );
}
