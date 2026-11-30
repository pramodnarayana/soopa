import { createRoute } from '@tanstack/react-router';
import { useState } from 'react';
import { EnvelopeFormPage } from '../../features/edi_envelopes/components/EnvelopeFormPage';
import { EnvelopesPanel } from '../../features/edi_envelopes/components/EnvelopesPanel';
import { AccountFormPage } from '../../features/partner_accounts/components/AccountFormPage';
import { InboundRouteFormPage } from '../../features/routes/components/InboundRouteFormPage';
import { OutboundRouteFormPage } from '../../features/routes/components/OutboundRouteFormPage';
import { AddConnectionPage } from '../../features/trading_partners/components/AddConnectionPage';
import { ConnectionsPanel } from '../../features/trading_partners/components/ConnectionsPanel';
import { CreatePartnerPage } from '../../features/trading_partners/components/CreatePartnerPage';
import { EditConnectionPage } from '../../features/trading_partners/components/EditConnectionPage';
import { InboundPanel } from '../../features/trading_partners/components/InboundPanel';
import { OutboundPanel } from '../../features/trading_partners/components/OutboundPanel';
import { PartnerAccountsPanel } from '../../features/trading_partners/components/PartnerAccountsPanel';
import { PartnerSettingsPanel } from '../../features/trading_partners/components/PartnerSettingsPanel';
import {
  PartnerWorkspaceShell,
  type PartnerWorkspaceTab,
} from '../../features/trading_partners/components/PartnerWorkspaceShell';
import { RotateRemoteCertPage } from '../../features/trading_partners/components/RotateRemoteCertPage';
import { TradingPartnersPage } from '../../features/trading_partners/components/TradingPartnersPage';
import { Route as appRoute } from '../tenant';

type PartnerSubView =
  | { readonly kind: 'tab'; readonly tab: PartnerWorkspaceTab }
  | { readonly kind: 'account-form'; readonly accountId?: string }
  | { readonly kind: 'add-connection'; readonly defaultProtocol: 'AS2' | 'SFTP' }
  | { readonly kind: 'edit-connection'; readonly connectionId: string }
  | { readonly kind: 'rotate-cert'; readonly connectionId: string }
  | { readonly kind: 'inbound-form'; readonly routeId?: string }
  | { readonly kind: 'outbound-form'; readonly routeId?: string }
  | { readonly kind: 'envelope-form'; readonly envelopeId?: string };

type PartnersView =
  | { readonly kind: 'list' }
  | { readonly kind: 'create' }
  | { readonly kind: 'workspace'; readonly partnerId: string; readonly sub: PartnerSubView };

function getActiveTab(sub: PartnerSubView): PartnerWorkspaceTab {
  switch (sub.kind) {
    case 'tab':
      return sub.tab;
    case 'account-form':
      return 'accounts';
    case 'add-connection':
    case 'edit-connection':
    case 'rotate-cert':
      return 'connections';
    case 'inbound-form':
      return 'inbound';
    case 'outbound-form':
      return 'outbound';
    case 'envelope-form':
      return 'envelopes';
  }
}

function StandalonePartnersRoute() {
  const [view, setView] = useState<PartnersView>({ kind: 'list' });

  if (view.kind === 'create') {
    return (
      <CreatePartnerPage
        onBack={() => setView({ kind: 'list' })}
        onCreated={(partnerId) =>
          setView({ kind: 'workspace', partnerId, sub: { kind: 'tab', tab: 'accounts' } })
        }
      />
    );
  }

  if (view.kind === 'workspace') {
    const { partnerId, sub } = view;
    const goTab = (tab: PartnerWorkspaceTab) =>
      setView({ kind: 'workspace', partnerId, sub: { kind: 'tab', tab } });

    return (
      <PartnerWorkspaceShell
        partnerId={partnerId}
        activeTab={getActiveTab(sub)}
        onBack={() => setView({ kind: 'list' })}
        onSelectTab={goTab}
      >
        {sub.kind === 'tab' && sub.tab === 'accounts' ? (
          <PartnerAccountsPanel
            partnerId={partnerId}
            onAddAccount={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'account-form' } })
            }
            onEditAccount={(accountId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'account-form', accountId } })
            }
            onAddInboundRoute={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'inbound-form' } })
            }
            onEditInboundRoute={(routeId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'inbound-form', routeId } })
            }
            onAddOutboundRoute={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'outbound-form' } })
            }
            onEditOutboundRoute={(routeId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'outbound-form', routeId } })
            }
          />
        ) : null}

        {sub.kind === 'tab' && sub.tab === 'connections' ? (
          <ConnectionsPanel
            partnerId={partnerId}
            onAddConnection={(defaultProtocol) =>
              setView({
                kind: 'workspace',
                partnerId,
                sub: { kind: 'add-connection', defaultProtocol },
              })
            }
            onEditConnection={(connectionId) =>
              setView({
                kind: 'workspace',
                partnerId,
                sub: { kind: 'edit-connection', connectionId },
              })
            }
            onRotateRemoteCert={(connectionId) =>
              setView({
                kind: 'workspace',
                partnerId,
                sub: { kind: 'rotate-cert', connectionId },
              })
            }
          />
        ) : null}

        {sub.kind === 'tab' && sub.tab === 'inbound' ? (
          <InboundPanel
            partnerId={partnerId}
            onAddInboundRoute={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'inbound-form' } })
            }
            onEditInboundRoute={(routeId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'inbound-form', routeId } })
            }
          />
        ) : null}

        {sub.kind === 'tab' && sub.tab === 'outbound' ? (
          <OutboundPanel
            partnerId={partnerId}
            onAddConnection={(defaultProtocol) =>
              setView({
                kind: 'workspace',
                partnerId,
                sub: { kind: 'add-connection', defaultProtocol },
              })
            }
            onAddOutboundRoute={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'outbound-form' } })
            }
            onEditOutboundRoute={(routeId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'outbound-form', routeId } })
            }
          />
        ) : null}

        {sub.kind === 'tab' && sub.tab === 'envelopes' ? (
          <EnvelopesPanel
            partnerId={partnerId}
            onAddEnvelope={() =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'envelope-form' } })
            }
            onEditEnvelope={(envelopeId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'envelope-form', envelopeId } })
            }
          />
        ) : null}

        {sub.kind === 'tab' && sub.tab === 'settings' ? (
          <PartnerSettingsPanel partnerId={partnerId} onDeleted={() => setView({ kind: 'list' })} />
        ) : null}

        {sub.kind === 'account-form' ? (
          <AccountFormPage
            partnerId={partnerId}
            accountId={sub.accountId}
            onBack={() => goTab('accounts')}
          />
        ) : null}

        {sub.kind === 'add-connection' ? (
          <AddConnectionPage
            partnerId={partnerId}
            defaultProtocol={sub.defaultProtocol}
            onBack={() => goTab('connections')}
          />
        ) : null}

        {sub.kind === 'edit-connection' ? (
          <EditConnectionPage
            partnerId={partnerId}
            connectionId={sub.connectionId}
            onBack={() => goTab('connections')}
            onRotateRemoteCert={(connectionId) =>
              setView({ kind: 'workspace', partnerId, sub: { kind: 'rotate-cert', connectionId } })
            }
          />
        ) : null}

        {sub.kind === 'rotate-cert' ? (
          <RotateRemoteCertPage
            partnerId={partnerId}
            connectionId={sub.connectionId}
            onBack={() => goTab('connections')}
          />
        ) : null}

        {sub.kind === 'inbound-form' ? (
          <InboundRouteFormPage
            partnerId={partnerId}
            routeId={sub.routeId}
            onBack={() => goTab('inbound')}
          />
        ) : null}

        {sub.kind === 'outbound-form' ? (
          <OutboundRouteFormPage
            partnerId={partnerId}
            routeId={sub.routeId}
            onBack={() => goTab('outbound')}
          />
        ) : null}

        {sub.kind === 'envelope-form' ? (
          <EnvelopeFormPage
            partnerId={partnerId}
            envelopeId={sub.envelopeId}
            onBack={() => goTab('envelopes')}
          />
        ) : null}
      </PartnerWorkspaceShell>
    );
  }

  return (
    <TradingPartnersPage
      onAddPartner={() => setView({ kind: 'create' })}
      onSelectPartner={(partnerId) =>
        setView({ kind: 'workspace', partnerId, sub: { kind: 'tab', tab: 'accounts' } })
      }
      onAddConnection={(partnerId, defaultProtocol) =>
        setView({
          kind: 'workspace',
          partnerId,
          sub: { kind: 'add-connection', defaultProtocol },
        })
      }
    />
  );
}

export const Route = createRoute({
  getParentRoute: () => appRoute,
  path: '/partners',
  component: StandalonePartnersRoute,
});
