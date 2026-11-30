import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { AlertTriangle, Loader2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import {
  useCreateEdiEnvelopeMutation,
  useDeleteEdiEnvelopeMutation,
  useEdiEnvelopesQuery,
} from '../../edi_envelopes/api/ediEnvelopesApi';
import { EdiEnvelopeFormFields } from '../../edi_envelopes/components/EdiEnvelopeFormFields';
import type { EdiEnvelopeItem } from '../../edi_envelopes/types';
import {
  createEmptyEnvelopeDraft,
  type EdiEnvelopeDraft,
  validateAndBuildEnvelopeFields,
} from '../../edi_envelopes/utils/envelopeDraft';
import { formatEdiEnvelopePreview } from '../../edi_envelopes/utils/envelopePreview';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import type { PartnerAccountItem } from '../../partner_accounts/types';
import { useTradingPartnersQuery } from '../../trading_partners/api/tradingPartnerHooks';
import type { TradingPartner } from '../../trading_partners/types';
import {
  useCreateOutboundRouteMutation,
  useOutboundRoutesQuery,
  useUpdateOutboundRouteMutation,
} from '../api/outboundRouteHooks';
import type { OutboundRouteItem } from '../types';
import {
  EDI_DOCUMENT_TYPES,
  findOutboundConflictForDraft,
  normalizeTxType,
} from '../utils/routeRules';

const CUSTOM_DOC_SENTINEL = '__CUSTOM__';
const NEW_ENVELOPE_SENTINEL = '__NEW_ENVELOPE__';
const ALL_ACCOUNTS_SENTINEL = '__ALL_ACCOUNTS__';

export interface OutboundRouteFormPageProps {
  readonly partnerId: string;
  readonly routeId?: string;
  readonly onBack: () => void;
}

export function OutboundRouteFormPage({ partnerId, routeId, onBack }: OutboundRouteFormPageProps) {
  const routesQuery = useOutboundRoutesQuery();
  const partnersQuery = useTradingPartnersQuery();
  const envelopesQuery = useEdiEnvelopesQuery(partnerId);
  const accountsQuery = usePartnerAccountsQuery(partnerId);

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );

  const existingRoute = useMemo(
    () =>
      routeId
        ? ((routesQuery.data ?? []).find(
            (r) => r.route_id === routeId && r.trading_partner_id === partnerId,
          ) ?? null)
        : null,
    [routesQuery.data, partnerId, routeId],
  );

  const outboundRoutes = routesQuery.data ?? [];
  const partnerEnvelopes = envelopesQuery.data ?? [];
  const partnerAccounts = accountsQuery.data ?? [];

  const isLoading =
    (Boolean(routeId) && routesQuery.isLoading) ||
    partnersQuery.isLoading ||
    envelopesQuery.isLoading ||
    accountsQuery.isLoading;

  const loadError =
    partnersQuery.error ??
    (routeId ? routesQuery.error : null) ??
    envelopesQuery.error ??
    accountsQuery.error;

  if (isLoading) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Outbound"
          title={routeId ? 'Edit Outbound Route' : 'Add Outbound Route'}
          onBack={onBack}
        />
        <div className="space-y-6">
          <Skeleton className="h-36 w-full rounded-md" />
          <Skeleton className="h-44 w-full rounded-md" />
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Outbound"
          title={routeId ? 'Edit Outbound Route' : 'Add Outbound Route'}
          onBack={onBack}
        />
        <div role="alert" className="flex flex-col items-start gap-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>Failed to load outbound route configuration</span>
          </div>
          <p className="text-xs text-muted-foreground">
            {loadError instanceof Error ? loadError.message : 'An unexpected error occurred.'}
          </p>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                void partnersQuery.refetch();
                void routesQuery.refetch();
                void envelopesQuery.refetch();
                void accountsQuery.refetch();
              }}
            >
              Retry
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={onBack}>
              Back
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (!partner) {
    return null;
  }

  if (routeId && !existingRoute) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Outbound" title="Edit Outbound Route" onBack={onBack} />
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">Outbound route not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  return (
    <OutboundRouteFormContent
      key={existingRoute?.route_id ?? `new-outbound-${partner.id}`}
      partner={partner}
      existingRoute={existingRoute}
      partnerAccounts={partnerAccounts}
      allOutboundRoutes={outboundRoutes}
      partnerEnvelopes={partnerEnvelopes}
      onBack={onBack}
    />
  );
}

interface OutboundRouteFormContentProps {
  readonly partner: TradingPartner;
  readonly existingRoute: OutboundRouteItem | null;
  readonly partnerAccounts: readonly PartnerAccountItem[];
  readonly allOutboundRoutes: readonly OutboundRouteItem[];
  readonly partnerEnvelopes: readonly EdiEnvelopeItem[];
  readonly onBack: () => void;
}

function resolveInitialConnValue(route: OutboundRouteItem | null): string {
  if (!route) return '';
  if (route.as2_connection_id) return `AS2:${route.as2_connection_id}`;
  if (route.sftp_connection_id) return `SFTP:${route.sftp_connection_id}`;
  return '';
}

function resolveInitialDocType(txType: string | null | undefined): {
  preset: string;
  custom: string;
} {
  const normalized = normalizeTxType(txType);
  if (EDI_DOCUMENT_TYPES.some((d) => d.code === normalized)) {
    return { preset: normalized, custom: '' };
  }
  return { preset: CUSTOM_DOC_SENTINEL, custom: normalized };
}

function OutboundRouteFormContent({
  partner,
  existingRoute,
  partnerAccounts,
  allOutboundRoutes,
  partnerEnvelopes,
  onBack,
}: OutboundRouteFormContentProps) {
  const { toast } = useToast();
  const createOutbound = useCreateOutboundRouteMutation();
  const updateOutbound = useUpdateOutboundRouteMutation();
  const createEnvelope = useCreateEdiEnvelopeMutation();
  const deleteEnvelope = useDeleteEdiEnvelopeMutation();

  const isEdit = existingRoute !== null;
  const [active, setActive] = useState(existingRoute?.active ?? true);

  const initialEnvelope = useMemo(() => {
    if (existingRoute?.edi_envelope_id) {
      return partnerEnvelopes.find((e) => e.id === existingRoute.edi_envelope_id) ?? null;
    }
    return partnerEnvelopes[0] ?? null;
  }, [existingRoute, partnerEnvelopes]);

  const initialDoc = resolveInitialDocType(existingRoute?.transaction_type);

  const [partnerAccountId, setPartnerAccountId] = useState(
    existingRoute?.partner_account_id ?? ALL_ACCOUNTS_SENTINEL,
  );
  const [name, setName] = useState(existingRoute?.name ?? '');
  const [nameTouched, setNameTouched] = useState(isEdit);
  const [docPreset, setDocPreset] = useState(initialDoc.preset);
  const [customDocType, setCustomDocType] = useState(initialDoc.custom);
  const [selectedConnValue, setSelectedConnValue] = useState(
    resolveInitialConnValue(existingRoute),
  );

  // Outbound EDI Envelope selection or inline creation
  const [selectedEnvelopeId, setSelectedEnvelopeId] = useState<string>(
    initialEnvelope?.id ?? NEW_ENVELOPE_SENTINEL,
  );
  const [newEnvelopeDraft, setNewEnvelopeDraft] = useState<EdiEnvelopeDraft>(() =>
    createEmptyEnvelopeDraft(partner.name),
  );

  const selectedEnvelope = useMemo(
    () =>
      selectedEnvelopeId !== NEW_ENVELOPE_SENTINEL
        ? (partnerEnvelopes.find((e) => e.id === selectedEnvelopeId) ?? null)
        : null,
    [partnerEnvelopes, selectedEnvelopeId],
  );

  const resolvedAccountId = partnerAccountId !== ALL_ACCOUNTS_SENTINEL ? partnerAccountId : null;

  const effectiveTxType =
    docPreset === CUSTOM_DOC_SENTINEL ? normalizeTxType(customDocType) : docPreset;

  const conflictingRoute = useMemo(
    () =>
      findOutboundConflictForDraft(
        allOutboundRoutes,
        partner.id,
        effectiveTxType,
        existingRoute?.route_id,
        resolvedAccountId,
      ),
    [allOutboundRoutes, effectiveTxType, existingRoute?.route_id, partner.id, resolvedAccountId],
  );

  const partnerConnectionOptions = useMemo(
    () => [
      ...partner.as2_connections.map((c) => ({
        value: `AS2:${c.id}`,
        kind: 'AS2' as const,
        id: c.id,
        label: `AS2 · ${c.name} (${c.environment} · ${c.remote_as2_id})`,
      })),
      ...partner.sftp_connections.map((c) => ({
        value: `SFTP:${c.id}`,
        kind: 'SFTP' as const,
        id: c.id,
        label: `SFTP · ${c.name} (${c.environment} · ${c.host})`,
      })),
    ],
    [partner],
  );

  const effectiveConnValue = useMemo(() => {
    if (partnerConnectionOptions.some((o) => o.value === selectedConnValue)) {
      return selectedConnValue;
    }
    return partnerConnectionOptions[0]?.value ?? '';
  }, [partnerConnectionOptions, selectedConnValue]);

  const handleEnvelopeSelectionChange = (nextId: string) => {
    setSelectedEnvelopeId(nextId);
    if (nextId === NEW_ENVELOPE_SENTINEL) {
      setNewEnvelopeDraft(createEmptyEnvelopeDraft(partner.name));
    }
  };

  const selectedAccount = useMemo(
    () =>
      resolvedAccountId ? (partnerAccounts.find((a) => a.id === resolvedAccountId) ?? null) : null,
    [partnerAccounts, resolvedAccountId],
  );

  const suggestedName = useMemo(() => {
    const docLabel = effectiveTxType === '*' ? 'Outbound' : `Outbound ${effectiveTxType}`;
    if (selectedAccount) {
      return `${partner.name} (${selectedAccount.name}) — ${docLabel}`;
    }
    return `${partner.name} ${docLabel}`;
  }, [effectiveTxType, partner.name, selectedAccount]);
  const displayedName = nameTouched ? name : name || suggestedName;

  const selectedEnvelopePreview = useMemo(() => {
    if (!selectedEnvelope) return '';
    return formatEdiEnvelopePreview({
      standard: selectedEnvelope.standard,
      version: selectedEnvelope.version,
      usageIndicator: selectedEnvelope.usage_indicator,
      syntaxIdentifier:
        selectedEnvelope.standard === 'EDIFACT' ? selectedEnvelope.syntax_identifier : null,
      interchangeSenderQualifier: selectedEnvelope.interchange_sender_qualifier,
      interchangeSenderId: selectedEnvelope.interchange_sender_id,
      interchangeReceiverQualifier: selectedEnvelope.interchange_receiver_qualifier,
      interchangeReceiverId: selectedEnvelope.interchange_receiver_id,
      gsSenderId: selectedEnvelope.standard === 'X12' ? selectedEnvelope.gs_sender_id : null,
      gsReceiverId: selectedEnvelope.standard === 'X12' ? selectedEnvelope.gs_receiver_id : null,
      transactionType: effectiveTxType,
    });
  }, [effectiveTxType, selectedEnvelope]);

  const isPending =
    createOutbound.isPending ||
    updateOutbound.isPending ||
    createEnvelope.isPending ||
    deleteEnvelope.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const finalName = displayedName.trim();
    if (!finalName) {
      toast({ title: 'Route name is required', variant: 'destructive' });
      return;
    }
    if (docPreset === CUSTOM_DOC_SENTINEL && !customDocType.trim()) {
      toast({ title: 'Enter a custom document code or select a preset', variant: 'destructive' });
      return;
    }
    const chosenConn = partnerConnectionOptions.find((o) => o.value === effectiveConnValue);
    if (!chosenConn) {
      toast({
        title: 'Target connection is required',
        description: `Attach an AS2 or SFTP connection to ${partner.name} first.`,
        variant: 'destructive',
      });
      return;
    }

    let newlyCreatedEnvelopeId: string | null = null;
    try {
      let resolvedEnvelopeId: string;
      if (selectedEnvelope) {
        resolvedEnvelopeId = selectedEnvelope.id;
      } else {
        const built = validateAndBuildEnvelopeFields(newEnvelopeDraft, partner.name);
        if (!built.ok) {
          toast({ title: built.error, variant: 'destructive' });
          return;
        }
        const created = await createEnvelope.mutateAsync({
          trading_partner_id: partner.id,
          ...built.payload,
        });
        resolvedEnvelopeId = created.id;
        newlyCreatedEnvelopeId = created.id;
      }

      if (isEdit && existingRoute) {
        await updateOutbound.mutateAsync({
          routeId: existingRoute.route_id,
          payload: {
            name: finalName,
            partner_account_id: resolvedAccountId,
            transaction_type: effectiveTxType,
            edi_envelope_id: resolvedEnvelopeId,
            as2_connection_id: chosenConn.kind === 'AS2' ? chosenConn.id : null,
            sftp_connection_id: chosenConn.kind === 'SFTP' ? chosenConn.id : null,
            active,
          },
        });
      } else {
        await createOutbound.mutateAsync({
          trading_partner_id: partner.id,
          partner_account_id: resolvedAccountId ?? undefined,
          name: finalName,
          transaction_type: effectiveTxType,
          edi_envelope_id: resolvedEnvelopeId,
          as2_connection_id: chosenConn.kind === 'AS2' ? chosenConn.id : undefined,
          sftp_connection_id: chosenConn.kind === 'SFTP' ? chosenConn.id : undefined,
        });
      }

      toast({
        title: isEdit ? 'Outbound route updated' : 'Outbound route configured',
        variant: 'success',
      });
      onBack();
    } catch (err) {
      if (newlyCreatedEnvelopeId) {
        try {
          await deleteEnvelope.mutateAsync(newlyCreatedEnvelopeId);
        } catch {
          // Best-effort compensation; primary route error is surfaced below
        }
      }
      toast({
        title: isEdit ? 'Failed to update outbound route' : 'Failed to create outbound route',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Outbound"
        title={isEdit && existingRoute ? existingRoute.name : 'Add Outbound Route'}
        onBack={onBack}
        statusToggle={
          isEdit && existingRoute
            ? {
                checked: active,
                disabled: isPending,
                label: `Toggle status for ${existingRoute.name}`,
                onCheckedChange: setActive,
              }
            : undefined
        }
        actions={
          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
              Cancel
            </Button>
            <Button type="submit" form="outbound-route-form" size="sm" disabled={isPending}>
              {isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {isEdit ? 'Save Changes' : 'Save Outbound Route'}
            </Button>
          </div>
        }
      />

      <form id="outbound-route-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <FormSection title="Scope & Delivery Channel">
          <div className="space-y-2">
            <Label htmlFor="outb_name">Route Name *</Label>
            <Input
              id="outb_name"
              autoFocus={!isEdit}
              value={displayedName}
              onChange={(e) => {
                setNameTouched(true);
                setName(e.target.value);
              }}
              placeholder={`${partner.name} Outbound 990`}
              disabled={isPending}
              required
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {partnerAccounts.length > 0 || existingRoute?.partner_account_id ? (
              <div className="space-y-2">
                <Label htmlFor="outb_account">Account</Label>
                <Select
                  value={partnerAccountId}
                  onValueChange={setPartnerAccountId}
                  disabled={isPending}
                >
                  <SelectTrigger id="outb_account">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={ALL_ACCOUNTS_SENTINEL}>All accounts</SelectItem>
                    {partnerAccounts.map((acct) => (
                      <SelectItem key={acct.id} value={acct.id}>
                        {acct.name} ({acct.account_id})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            <div className="space-y-2">
              <Label htmlFor="outb_doc">Document Type *</Label>
              <Select value={docPreset} onValueChange={setDocPreset} disabled={isPending}>
                <SelectTrigger id="outb_doc">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {EDI_DOCUMENT_TYPES.map((d) => (
                    <SelectItem key={d.code} value={d.code}>
                      {d.label}
                    </SelectItem>
                  ))}
                  <SelectItem value={CUSTOM_DOC_SENTINEL}>Custom document code…</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          {docPreset === CUSTOM_DOC_SENTINEL ? (
            <div className="space-y-2 sm:max-w-xs">
              <Label htmlFor="outb_doc_custom">Custom Code *</Label>
              <Input
                id="outb_doc_custom"
                value={customDocType}
                onChange={(e) => setCustomDocType(e.target.value)}
                placeholder="e.g. 852 or INVRPT"
                className="font-mono text-xs uppercase"
                disabled={isPending}
                required
              />
            </div>
          ) : null}

          {conflictingRoute ? (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-md border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3.5 py-2.5 text-xs text-[var(--status-warning-fg)]"
            >
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                {partner.name}
                {selectedAccount ? ` (${selectedAccount.name})` : ' (all accounts)'} already has an
                active outbound route for{' '}
                <span className="font-mono font-medium">{effectiveTxType}</span> (&ldquo;
                {conflictingRoute.name}&rdquo;). Choose a different account or document type, or
                edit the existing route.
              </span>
            </div>
          ) : null}

          <div className="space-y-2">
            <Label htmlFor="outb_conn">Connection *</Label>
            {partnerConnectionOptions.length === 0 ? (
              <p className="rounded-md border border-border bg-muted/30 px-3.5 py-2.5 text-xs text-muted-foreground">
                {partner.name} has no AS2 or SFTP connections yet. Add a connection on the
                Connections tab first.
              </p>
            ) : (
              <Select
                value={effectiveConnValue}
                onValueChange={setSelectedConnValue}
                disabled={isPending}
              >
                <SelectTrigger id="outb_conn">
                  <SelectValue placeholder="Select AS2 or SFTP connection" />
                </SelectTrigger>
                <SelectContent>
                  {partnerConnectionOptions.map((opt) => (
                    <SelectItem key={opt.value} value={opt.value}>
                      {opt.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
        </FormSection>

        <FormSection title="Outbound EDI Envelope">
          <div className="space-y-5">
            {partnerEnvelopes.length > 0 ? (
              <div className="space-y-2">
                <Label htmlFor="outb_env_select">Outbound Envelope *</Label>
                <Select
                  value={selectedEnvelope ? selectedEnvelope.id : NEW_ENVELOPE_SENTINEL}
                  onValueChange={handleEnvelopeSelectionChange}
                  disabled={isPending}
                >
                  <SelectTrigger id="outb_env_select">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {partnerEnvelopes.map((env) => (
                      <SelectItem key={env.id} value={env.id}>
                        {env.name} ({env.standard} · {env.version} · {env.usage_indicator})
                      </SelectItem>
                    ))}
                    <SelectItem value={NEW_ENVELOPE_SENTINEL}>+ Create new envelope</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            {selectedEnvelope ? (
              <div className="space-y-3 rounded-md border border-border bg-muted/20 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-medium text-foreground">
                      {selectedEnvelope.name}
                    </span>
                    <Badge variant="outline" className="font-mono text-[10px] font-normal">
                      {selectedEnvelope.standard} · {selectedEnvelope.version} ·{' '}
                      {selectedEnvelope.usage_indicator === 'T' ? 'Test (T)' : 'Prod (P)'}
                    </Badge>
                  </div>
                  <span className="text-[11px] text-muted-foreground">Shared · Envelopes tab</span>
                </div>
                <pre className="overflow-x-auto rounded-md border border-border bg-background px-3.5 py-2.5 font-mono text-[11px] leading-relaxed text-foreground">
                  {selectedEnvelopePreview}
                </pre>
              </div>
            ) : (
              <div className="rounded-md border border-border bg-muted/10 p-4">
                <EdiEnvelopeFormFields
                  draft={newEnvelopeDraft}
                  onChange={setNewEnvelopeDraft}
                  partnerName={partner.name}
                  transactionType={effectiveTxType}
                  disabled={isPending}
                  idPrefix="outb_env"
                />
              </div>
            )}
          </div>
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isPending}>
            {isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            {isEdit ? 'Save Changes' : 'Save Outbound Route'}
          </Button>
        </div>
      </form>
    </div>
  );
}
