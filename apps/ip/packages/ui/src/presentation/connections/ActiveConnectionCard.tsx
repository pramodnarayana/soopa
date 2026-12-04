import { Button, StatusBadge, StatusTone, useClipboardCopy } from '@soopa/ui';
import { ArrowUpRight, Check, Copy, Trash2 } from 'lucide-react';
import type React from 'react';
import { toast } from 'sonner';
import type { CatalogAppSummary } from '../../domain/catalog';
import { buildIngressWebhookUrl, type Connection } from '../../domain/connection';
import { ConnectorPropertyKey, EngineConnectorId } from '../../domain/enums';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { mapConnectionStatusTone } from '../shared/status-mapping';

export interface ActiveConnectionCardProps {
  readonly connection: Connection;
  readonly catalogApp?: CatalogAppSummary;
  readonly baseUrl?: string;
  readonly tenantSlug: string;
  readonly detailHref?: string;
  readonly onOpenDetail: (connectionId: string) => void;
  readonly onRequestDelete?: (connection: Connection) => void;
}

export interface CardKeyDownInspectionEvent {
  readonly key: string;
  readonly target: unknown;
  readonly currentTarget: unknown;
}

export function shouldActivateCardOnKeyDown(event: CardKeyDownInspectionEvent): boolean {
  if (event.target !== event.currentTarget) {
    return false;
  }
  return event.key === 'Enter' || event.key === ' ';
}

export function ActiveConnectionCard({
  connection,
  catalogApp,
  baseUrl,
  tenantSlug,
  detailHref,
  onOpenDetail,
  onRequestDelete,
}: ActiveConnectionCardProps): React.JSX.Element {
  const { copied: copiedWebhook, copyText } = useClipboardCopy();

  const rawEndpointSlug = connection.publicConfig?.[ConnectorPropertyKey.ENDPOINT_SLUG];
  const endpointSlug =
    typeof rawEndpointSlug === 'string'
      ? rawEndpointSlug.trim()
      : connection.appId === EngineConnectorId.WEBHOOK
        ? connection.id
        : undefined;

  const canCopyWebhook = Boolean(
    tenantSlug.trim() && connection.appId.trim() && connection.id.trim(),
  );

  const handleCopyWebhook = async (): Promise<void> => {
    const webhookUrl = buildIngressWebhookUrl(
      baseUrl,
      tenantSlug,
      connection.appId,
      connection.id,
      endpointSlug,
    );
    const copied = await copyText(webhookUrl);
    if (copied) {
      toast.success('Webhook URL copied to clipboard.');
    } else {
      toast.error('Unable to copy webhook URL to clipboard.');
    }
  };

  return (
    <article
      onKeyDown={(e) => {
        if (shouldActivateCardOnKeyDown(e)) {
          e.preventDefault();
          onOpenDetail(connection.id);
        }
      }}
      className="relative flex flex-col justify-between rounded-2xl border border-border bg-card p-5 text-left shadow-xs transition-all hover:border-primary/50 hover:shadow-md has-[.card-primary-action:focus-visible]:ring-2 has-[.card-primary-action:focus-visible]:ring-ring"
    >
      <header className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <ConnectorIcon
            appId={connection.appId}
            displayName={catalogApp?.displayName ?? connection.name}
            iconUrl={catalogApp?.iconUrl}
            category={catalogApp?.category}
            runtimeArchitecture={catalogApp?.runtimeArchitecture}
            size="md"
          />
          <div className="min-w-0">
            <h3 className="truncate font-semibold text-foreground text-sm leading-tight">
              {detailHref ? (
                <a
                  href={detailHref}
                  onClick={(event) => {
                    if (
                      !event.metaKey &&
                      !event.ctrlKey &&
                      !event.shiftKey &&
                      !event.altKey &&
                      event.button === 0
                    ) {
                      event.preventDefault();
                      onOpenDetail(connection.id);
                    }
                  }}
                  className="card-primary-action cursor-pointer truncate text-left font-semibold text-foreground text-sm leading-tight after:absolute after:inset-0 focus-visible:outline-none"
                >
                  {connection.name}
                </a>
              ) : (
                <button
                  type="button"
                  onClick={() => onOpenDetail(connection.id)}
                  className="card-primary-action cursor-pointer truncate text-left font-semibold text-foreground text-sm leading-tight after:absolute after:inset-0 focus-visible:outline-none"
                >
                  {connection.name}
                </button>
              )}
            </h3>
            <span className="block truncate font-mono text-xs text-muted-foreground">
              {catalogApp?.displayName ?? connection.appId} · {connection.appId}
            </span>
          </div>
        </div>
        <StatusBadge label={connection.status} tone={mapConnectionStatusTone(connection.status)} />
      </header>

      {endpointSlug ? (
        <div className="mt-3 flex items-center justify-between rounded-xl border border-[var(--status-replay-border)] bg-[var(--status-replay-bg)] px-3 py-2 text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="shrink-0 rounded border border-[var(--status-replay-border)] bg-background/70 px-1.5 py-0.5 font-mono text-[10px] font-bold text-[var(--status-replay-fg)]">
              POST
            </span>
            <span className="truncate font-mono text-[11px] text-foreground">
              /api/v1/ingress/{tenantSlug}/{endpointSlug}
            </span>
          </div>
        </div>
      ) : null}

      <footer className="mt-5 flex items-center justify-between border-t border-border/60 pt-3">
        <StatusBadge label={connection.authType} tone={StatusTone.NEUTRAL} />

        <div className="relative z-10 flex items-center gap-1.5">
          {canCopyWebhook ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!tenantSlug.trim()}
              onClick={() => void handleCopyWebhook()}
              className="h-8 gap-1.5 text-xs font-medium"
            >
              {copiedWebhook ? (
                <>
                  <Check className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  <span>Copy Webhook</span>
                </>
              )}
            </Button>
          ) : null}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => onOpenDetail(connection.id)}
            className="h-8 gap-1.5 text-xs font-medium"
          >
            <ArrowUpRight className="h-3.5 w-3.5" />
            <span>Manage Entities</span>
          </Button>
          {onRequestDelete ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 w-8 p-0 text-muted-foreground hover:text-destructive hover:bg-destructive/10"
              onClick={() => onRequestDelete(connection)}
              aria-label={`Delete ${connection.name}`}
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          ) : null}
        </div>
      </footer>
    </article>
  );
}
