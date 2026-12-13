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
import { Switch } from '@soopa/ui/components/ui/switch';
import { AlertTriangle, ArrowDown, ArrowRight, Loader2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useRef, useState } from 'react';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import type { PartnerAccountItem } from '../../partner_accounts/types';
import { useTradingPartnersQuery } from '../../trading_partners/api/tradingPartnerHooks';
import type { TradingPartner } from '../../trading_partners/types';
import {
  useCreateInboundRouteMutation,
  useInboundRoutesQuery,
  useUpdateInboundRouteMutation,
} from '../api/inboundRouteHooks';
import { type RouteDestinationOption, useTenantDestinations } from '../hooks/useTenantDestinations';
import {
  DestinationType,
  Direction,
  FunctionalAckMode,
  type InboundRouteItem,
  ProcessingMode,
  WEBHOOK_PAYLOAD_FORMAT_OPTIONS,
  WebhookPayloadFormat,
} from '../types';
import { EDI_DOCUMENT_TYPES, findConflictsForDraft } from '../utils/routeRules';
import {
  buildContentRulePayload,
  ContentMatchRuleFields,
  type ContentRuleBuildResult,
  type ContentRuleFormState,
  resolveInitialRuleState,
} from './ContentMatchRuleFields';
import {
  FunctionalAckOverrideSection,
  INHERIT_ACK_MODE_VALUE,
} from './FunctionalAckOverrideSection';
import { PartnerAccountSelectField } from './PartnerAccountSelectField';

const CUSTOM_DOC_VALUE = '__custom__';
const NO_ACCOUNT_VALUE = '__ALL_ACCOUNTS__';

const PROCESSING_MODE_OPTIONS: readonly { value: ProcessingMode; label: string }[] = [
  { value: ProcessingMode.TRANSFORM, label: 'Transform to JSON' },
  { value: ProcessingMode.PASSTHROUGH, label: 'Raw Passthrough' },
];

function SegmentedRadioGroup<T extends string>({
  ariaLabel,
  ariaLabelledBy,
  options,
  value,
  disabled,
  onChange,
}: {
  readonly ariaLabel?: string;
  readonly ariaLabelledBy?: string;
  readonly options: readonly { readonly value: T; readonly label: string }[];
  readonly value: T;
  readonly disabled?: boolean;
  readonly onChange: (next: T) => void;
}) {
  const btnRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const hasSelectedMatch = options.some((opt) => opt.value === value);

  const handleKeyDown = (idx: number, event: React.KeyboardEvent<HTMLButtonElement>) => {
    if (disabled || options.length === 0) return;
    let nextIdx: number | null = null;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      nextIdx = (idx + 1) % options.length;
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      nextIdx = (idx - 1 + options.length) % options.length;
    } else if (event.key === 'Home') {
      nextIdx = 0;
    } else if (event.key === 'End') {
      nextIdx = options.length - 1;
    }
    if (nextIdx === null) return;
    event.preventDefault();
    const target = options[nextIdx];
    if (!target) return;
    onChange(target.value);
    btnRefs.current[nextIdx]?.focus();
  };

  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      aria-labelledby={ariaLabelledBy}
      className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
    >
      {options.map((opt, idx) => {
        const selected = value === opt.value;
        const isFocusable = selected || (!hasSelectedMatch && idx === 0);
        return (
          <button
            key={opt.value}
            ref={(el) => {
              btnRefs.current[idx] = el;
            }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={isFocusable ? 0 : -1}
            disabled={disabled}
            onClick={() => onChange(opt.value)}
            onKeyDown={(e) => handleKeyDown(idx, e)}
            className={`rounded px-3.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50 ${
              selected
                ? 'bg-background text-foreground shadow-2xs'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

export interface InboundRouteFormPageProps {
  readonly partnerId: string;
  readonly routeId?: string;
  readonly onBack: () => void;
}

export function InboundRouteFormPage({ partnerId, routeId, onBack }: InboundRouteFormPageProps) {
  const routesQuery = useInboundRoutesQuery();
  const partnersQuery = useTradingPartnersQuery();
  const accountsQuery = usePartnerAccountsQuery(partnerId);
  const destinationsQuery = useTenantDestinations(Direction.INBOUND);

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

  const inboundRoutes = routesQuery.data ?? [];
  const partnerAccounts = accountsQuery.data ?? [];
  const allDestinations = destinationsQuery.data ?? [];

  const isLoading =
    (Boolean(routeId) && routesQuery.isLoading) ||
    partnersQuery.isLoading ||
    accountsQuery.isLoading ||
    destinationsQuery.isLoading;

  const loadError =
    partnersQuery.error ??
    (routeId ? routesQuery.error : null) ??
    accountsQuery.error ??
    destinationsQuery.error;

  if (isLoading) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Inbound"
          title={routeId ? 'Edit Inbound Route' : 'Add Inbound Route'}
          onBack={onBack}
        />
        <div className="space-y-6">
          <Skeleton className="h-36 w-full rounded-md" />
          <Skeleton className="h-28 w-full rounded-md" />
        </div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Inbound"
          title={routeId ? 'Edit Inbound Route' : 'Add Inbound Route'}
          onBack={onBack}
        />
        <div role="alert" className="flex flex-col items-start gap-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>Failed to load inbound route configuration</span>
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
                void accountsQuery.refetch();
                void destinationsQuery.refetch();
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
        <SubpageBreadcrumb section="Inbound" title="Edit Inbound Route" onBack={onBack} />
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">Inbound route not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  return (
    <InboundRouteFormContent
      key={existingRoute?.route_id ?? `new-inbound-${partner.id}`}
      partner={partner}
      existingRoute={existingRoute}
      partnerAccounts={partnerAccounts}
      allInboundRoutes={inboundRoutes}
      allDestinations={allDestinations}
      onBack={onBack}
    />
  );
}

interface InboundRouteFormContentProps {
  readonly partner: TradingPartner;
  readonly existingRoute: InboundRouteItem | null;
  readonly partnerAccounts: readonly PartnerAccountItem[];
  readonly allInboundRoutes: readonly InboundRouteItem[];
  readonly allDestinations: readonly RouteDestinationOption[];
  readonly onBack: () => void;
}

function resolveInitialDocState(txType: string | null | undefined): {
  preset: string;
  custom: string;
} {
  const normalized = (txType ?? '*').trim() || '*';
  const matchesPreset = EDI_DOCUMENT_TYPES.some((p) => p.code === normalized);
  if (matchesPreset) {
    return { preset: normalized, custom: '' };
  }
  return { preset: CUSTOM_DOC_VALUE, custom: normalized };
}

function resolveInitialTargetId(route: InboundRouteItem | null): string {
  if (!route) return '';
  return route.webhook_id ?? route.as2_connection_id ?? route.sftp_connection_id ?? '';
}

function InboundRouteFormContent({
  partner,
  existingRoute,
  partnerAccounts,
  allInboundRoutes,
  allDestinations,
  onBack,
}: InboundRouteFormContentProps) {
  const { toast } = useToast();
  const createInbound = useCreateInboundRouteMutation();
  const updateInbound = useUpdateInboundRouteMutation();

  const isEdit = existingRoute !== null;
  const initialDoc = resolveInitialDocState(existingRoute?.transaction_type);

  const [processingMode, setProcessingMode] = useState<ProcessingMode>(
    existingRoute?.processing_mode ?? ProcessingMode.TRANSFORM,
  );
  const [webhookPayloadFormat, setWebhookPayloadFormat] = useState<WebhookPayloadFormat>(
    existingRoute?.webhook_payload_format ?? WebhookPayloadFormat.EDI_JSON,
  );
  const [name, setName] = useState(existingRoute?.name ?? '');
  const [nameTouched, setNameTouched] = useState(isEdit);
  const [partnerAccountId, setPartnerAccountId] = useState(
    existingRoute?.partner_account_id ??
      ((existingRoute?.processing_mode ?? ProcessingMode.TRANSFORM) === ProcessingMode.PASSTHROUGH
        ? NO_ACCOUNT_VALUE
        : (partnerAccounts[0]?.id ?? '')),
  );
  const [docPreset, setDocPreset] = useState(initialDoc.preset);
  const [customDocCode, setCustomDocCode] = useState(initialDoc.custom);
  const [isaSender, setIsaSender] = useState(existingRoute?.isa_sender_id ?? '');
  const [isaReceiver, setIsaReceiver] = useState(existingRoute?.isa_receiver_id ?? '');
  const [gsSender, setGsSender] = useState(existingRoute?.gs_sender_id ?? '');
  const [gsReceiver, setGsReceiver] = useState(existingRoute?.gs_receiver_id ?? '');
  const [headersEnabled, setHeadersEnabled] = useState(
    Boolean(
      existingRoute?.isa_sender_id ||
        existingRoute?.isa_receiver_id ||
        existingRoute?.gs_sender_id ||
        existingRoute?.gs_receiver_id,
    ),
  );
  const [ruleForm, setRuleForm] = useState<ContentRuleFormState>(() =>
    resolveInitialRuleState(existingRoute?.content_match_rule),
  );

  const [active, setActive] = useState(existingRoute?.active ?? true);
  const [targetId, setTargetId] = useState(resolveInitialTargetId(existingRoute));
  const [functionalAckValue, setFunctionalAckValue] = useState<string>(
    existingRoute?.functional_ack_mode ?? INHERIT_ACK_MODE_VALUE,
  );
  const partnerDefaultAckMode: FunctionalAckMode =
    partner.functional_ack_mode ?? FunctionalAckMode.NONE;
  const resolvedAckOverride: FunctionalAckMode | null =
    functionalAckValue === INHERIT_ACK_MODE_VALUE
      ? null
      : (functionalAckValue as FunctionalAckMode);

  const effectiveDocType =
    docPreset === CUSTOM_DOC_VALUE ? customDocCode.trim().toUpperCase() || '*' : docPreset;

  const isTransformMode = processingMode === ProcessingMode.TRANSFORM;
  const allowAllAccounts = !isTransformMode;

  const effectiveAccountValue = useMemo(() => {
    if (isTransformMode) {
      if (partnerAccountId && partnerAccountId !== NO_ACCOUNT_VALUE) {
        return partnerAccountId;
      }
      return partnerAccounts[0]?.id ?? '';
    }
    return partnerAccountId || NO_ACCOUNT_VALUE;
  }, [isTransformMode, partnerAccountId, partnerAccounts]);

  const selectedAccount = useMemo(
    () =>
      effectiveAccountValue && effectiveAccountValue !== NO_ACCOUNT_VALUE
        ? (partnerAccounts.find((a) => a.id === effectiveAccountValue) ?? null)
        : null,
    [effectiveAccountValue, partnerAccounts],
  );

  const resolvedAccountId =
    effectiveAccountValue && effectiveAccountValue !== NO_ACCOUNT_VALUE
      ? effectiveAccountValue
      : null;

  const suggestedName = useMemo(() => {
    const docLabel = effectiveDocType === '*' ? 'All Inbound' : `${effectiveDocType} Inbound`;
    if (selectedAccount) {
      return `${partner.name} (${selectedAccount.name}) — ${docLabel}`;
    }
    return `${partner.name} — ${docLabel}`;
  }, [effectiveDocType, partner.name, selectedAccount]);

  const displayedName = nameTouched ? name : name || suggestedName;

  const destinations = useMemo(
    () =>
      allDestinations.filter((d) =>
        processingMode === ProcessingMode.TRANSFORM
          ? d.type === DestinationType.WEBHOOK
          : d.type === DestinationType.AS2 || d.type === DestinationType.SFTP,
      ),
    [allDestinations, processingMode],
  );

  const draftContentRule = useMemo(() => {
    if (processingMode === ProcessingMode.PASSTHROUGH || !ruleForm.enabled) return null;
    const built = buildContentRulePayload(ruleForm, effectiveDocType);
    return built.ok ? built.payload : null;
  }, [effectiveDocType, processingMode, ruleForm]);

  const draftMatch = useMemo(
    () => ({
      trading_partner_id: partner.id,
      partner_account_id: resolvedAccountId,
      isa_sender_id: headersEnabled ? isaSender.trim() || null : null,
      isa_receiver_id: headersEnabled ? isaReceiver.trim() || null : null,
      gs_sender_id: headersEnabled ? gsSender.trim() || null : null,
      gs_receiver_id: headersEnabled ? gsReceiver.trim() || null : null,
      transaction_type: effectiveDocType,
      content_match_rule: draftContentRule,
    }),
    [
      draftContentRule,
      effectiveDocType,
      gsReceiver,
      gsSender,
      headersEnabled,
      isaReceiver,
      isaSender,
      partner.id,
      resolvedAccountId,
    ],
  );

  const conflicts = useMemo(
    () => findConflictsForDraft(allInboundRoutes, draftMatch, existingRoute?.route_id),
    [allInboundRoutes, draftMatch, existingRoute?.route_id],
  );

  const isPending = createInbound.isPending || updateInbound.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const finalName = displayedName.trim();
    if (!finalName) {
      toast({ title: 'Route name is required', variant: 'destructive' });
      return;
    }

    const trimmedIsaSender = headersEnabled ? isaSender.trim() : '';
    const trimmedIsaReceiver = headersEnabled ? isaReceiver.trim() : '';
    const trimmedGsSender = headersEnabled ? gsSender.trim() : '';
    const trimmedGsReceiver = headersEnabled ? gsReceiver.trim() : '';
    const hasIsaSender = trimmedIsaSender.length > 0;
    const hasIsaReceiver = trimmedIsaReceiver.length > 0;

    if (headersEnabled && hasIsaSender !== hasIsaReceiver) {
      toast({
        title: 'Provide both ISA Sender and ISA Receiver, or leave both empty',
        variant: 'destructive',
      });
      return;
    }

    if (
      headersEnabled &&
      !hasIsaSender &&
      !hasIsaReceiver &&
      !trimmedGsSender &&
      !trimmedGsReceiver
    ) {
      toast({
        title: 'Enter ISA or GS header values, or turn off Inbound EDI Headers',
        variant: 'destructive',
      });
      return;
    }

    const effectiveRuleResult: ContentRuleBuildResult =
      processingMode === ProcessingMode.PASSTHROUGH
        ? { ok: true, payload: null }
        : buildContentRulePayload(ruleForm, effectiveDocType);
    if (!effectiveRuleResult.ok) {
      toast({ title: effectiveRuleResult.error, variant: 'destructive' });
      return;
    }

    if (isTransformMode && !resolvedAccountId) {
      toast({
        title: 'Partner account is required',
        description:
          'Select or create an account so transformed inbound documents deliver an account_id to the webhook.',
        variant: 'destructive',
      });
      return;
    }

    const dest = destinations.find((d) => d.id === targetId);
    if (!dest) {
      toast({
        title:
          processingMode === ProcessingMode.TRANSFORM
            ? 'Select a destination webhook'
            : 'Select a target AS2 or SFTP connection',
        variant: 'destructive',
      });
      return;
    }

    try {
      if (isEdit && existingRoute) {
        await updateInbound.mutateAsync({
          routeId: existingRoute.route_id,
          payload: {
            name: finalName,
            partner_account_id: resolvedAccountId,
            isa_sender_id: hasIsaSender ? trimmedIsaSender : null,
            isa_receiver_id: hasIsaReceiver ? trimmedIsaReceiver : null,
            gs_sender_id: trimmedGsSender || null,
            gs_receiver_id: trimmedGsReceiver || null,
            transaction_type: effectiveDocType,
            content_match_rule: effectiveRuleResult.payload,
            processing_mode: processingMode,
            webhook_payload_format:
              processingMode === ProcessingMode.TRANSFORM
                ? webhookPayloadFormat
                : WebhookPayloadFormat.EDI_JSON,
            webhook_id: dest.type === DestinationType.WEBHOOK ? dest.id : null,
            as2_connection_id: dest.type === DestinationType.AS2 ? dest.id : null,
            sftp_connection_id: dest.type === DestinationType.SFTP ? dest.id : null,
            functional_ack_mode: resolvedAckOverride,
            active,
          },
        });
        toast({ title: 'Inbound route updated', variant: 'success' });
      } else {
        await createInbound.mutateAsync({
          name: finalName,
          trading_partner_id: partner.id,
          partner_account_id: resolvedAccountId ?? undefined,
          isa_sender_id: hasIsaSender ? trimmedIsaSender : undefined,
          isa_receiver_id: hasIsaReceiver ? trimmedIsaReceiver : undefined,
          gs_sender_id: trimmedGsSender || undefined,
          gs_receiver_id: trimmedGsReceiver || undefined,
          transaction_type: effectiveDocType,
          content_match_rule: effectiveRuleResult.payload,
          processing_mode: processingMode,
          webhook_payload_format:
            processingMode === ProcessingMode.TRANSFORM
              ? webhookPayloadFormat
              : WebhookPayloadFormat.EDI_JSON,
          webhook_id: dest.type === DestinationType.WEBHOOK ? dest.id : undefined,
          as2_connection_id: dest.type === DestinationType.AS2 ? dest.id : undefined,
          sftp_connection_id: dest.type === DestinationType.SFTP ? dest.id : undefined,
          functional_ack_mode: resolvedAckOverride,
        });
        toast({ title: 'Inbound route created', variant: 'success' });
      }
      onBack();
    } catch (err) {
      toast({
        title: isEdit ? 'Failed to update inbound route' : 'Failed to create inbound route',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Inbound"
        title={isEdit && existingRoute ? existingRoute.name : 'Add Inbound Route'}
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
            <Button type="submit" form="inbound-route-form" size="sm" disabled={isPending}>
              {isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {isEdit ? 'Save Changes' : 'Create Route'}
            </Button>
          </div>
        }
      />

      <form id="inbound-route-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <FormSection title="Matching Rule">
          <div className="space-y-1.5">
            <Label htmlFor="inb_name">Route Name *</Label>
            <Input
              id="inb_name"
              autoFocus={!isEdit}
              value={displayedName}
              onChange={(e) => {
                setNameTouched(true);
                setName(e.target.value);
              }}
              placeholder={`${partner.name} — 204 Inbound`}
              disabled={isPending}
              required
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_auto_minmax(260px,320px)] lg:items-center">
            {/* Left: Conditions */}
            <div className="space-y-4 rounded-lg border border-input bg-muted/15 p-4">
              <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                Conditions
              </p>

              <div
                className={
                  docPreset === CUSTOM_DOC_VALUE
                    ? 'grid grid-cols-1 gap-4 sm:grid-cols-2'
                    : 'space-y-1.5'
                }
              >
                <div className="space-y-1.5">
                  <Label htmlFor="inb_doc_type">Document Type *</Label>
                  <Select value={docPreset} onValueChange={setDocPreset} disabled={isPending}>
                    <SelectTrigger id="inb_doc_type" className="bg-background">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {EDI_DOCUMENT_TYPES.map((preset) => (
                        <SelectItem key={preset.code} value={preset.code}>
                          {preset.label}
                        </SelectItem>
                      ))}
                      <SelectItem value={CUSTOM_DOC_VALUE}>Custom document code…</SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                {docPreset === CUSTOM_DOC_VALUE ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="inb_doc_custom">Custom Document Code *</Label>
                    <Input
                      id="inb_doc_custom"
                      value={customDocCode}
                      onChange={(e) => setCustomDocCode(e.target.value)}
                      placeholder="e.g. 944 or RECADV"
                      className="bg-background font-mono text-xs uppercase"
                      disabled={isPending}
                      required
                    />
                  </div>
                ) : null}
              </div>

              <div className="space-y-3 border-t border-border pt-4">
                <div className="flex items-center justify-between gap-4">
                  <Label
                    htmlFor="inb_headers_toggle"
                    className="cursor-pointer text-xs font-medium"
                  >
                    Inbound EDI Headers
                  </Label>
                  <Switch
                    id="inb_headers_toggle"
                    checked={headersEnabled}
                    onCheckedChange={setHeadersEnabled}
                    disabled={isPending}
                  />
                </div>

                {headersEnabled ? (
                  <div className="grid grid-cols-1 gap-3.5 rounded-md border border-input bg-card p-3.5 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="inb_isa_s">ISA Sender ID (ISA06)</Label>
                      <Input
                        id="inb_isa_s"
                        value={isaSender}
                        onChange={(e) => setIsaSender(e.target.value)}
                        placeholder="e.g. OPENAS2EDI"
                        className="font-mono text-xs uppercase"
                        disabled={isPending}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="inb_isa_r">ISA Receiver ID (ISA08)</Label>
                      <Input
                        id="inb_isa_r"
                        value={isaReceiver}
                        onChange={(e) => setIsaReceiver(e.target.value)}
                        placeholder="e.g. GLTP"
                        className="font-mono text-xs uppercase"
                        disabled={isPending}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="inb_gs_s">GS Sender ID (GS02)</Label>
                      <Input
                        id="inb_gs_s"
                        value={gsSender}
                        onChange={(e) => setGsSender(e.target.value)}
                        placeholder="Optional"
                        className="font-mono text-xs uppercase"
                        disabled={isPending}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="inb_gs_r">GS Receiver ID (GS03)</Label>
                      <Input
                        id="inb_gs_r"
                        value={gsReceiver}
                        onChange={(e) => setGsReceiver(e.target.value)}
                        placeholder="Optional"
                        className="font-mono text-xs uppercase"
                        disabled={isPending}
                      />
                    </div>
                  </div>
                ) : null}
              </div>

              {processingMode === ProcessingMode.TRANSFORM ? (
                <ContentMatchRuleFields
                  ruleForm={ruleForm}
                  setRuleForm={setRuleForm}
                  disabled={isPending}
                />
              ) : null}
            </div>

            {/* Center Connector Arrow */}
            <div aria-hidden="true" className="flex items-center justify-center">
              <div className="hidden items-center lg:flex">
                <div className="h-px w-4 bg-input" />
                <div className="flex h-8 w-8 items-center justify-center rounded-full border border-input bg-card text-foreground shadow-2xs">
                  <ArrowRight className="h-4 w-4" />
                </div>
                <div className="h-px w-4 bg-input" />
              </div>
              <div className="flex flex-col items-center lg:hidden">
                <div className="h-3 w-px bg-input" />
                <div className="flex h-8 w-8 items-center justify-center rounded-full border border-input bg-card text-foreground shadow-2xs">
                  <ArrowDown className="h-4 w-4" />
                </div>
                <div className="h-3 w-px bg-input" />
              </div>
            </div>

            {/* Right: Resolved Account */}
            <div className="space-y-3 rounded-lg border border-input bg-muted/15 p-4">
              <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                Target Account
              </p>

              <PartnerAccountSelectField
                id="inb_account"
                label={isTransformMode ? 'Account *' : 'Account'}
                tradingPartnerId={partner.id}
                partnerName={partner.name}
                accounts={partnerAccounts}
                value={effectiveAccountValue}
                onValueChange={setPartnerAccountId}
                allowAllAccounts={allowAllAccounts}
                allAccountsValue={NO_ACCOUNT_VALUE}
                allAccountsLabel="Partner-level (no account)"
                triggerClassName="bg-background"
                disabled={isPending}
              />

              <div className="flex items-center justify-between gap-2 rounded-md border border-border bg-card px-3 py-2 text-xs">
                {selectedAccount ? (
                  <>
                    <span className="truncate font-mono text-foreground">
                      {selectedAccount.account_id}
                    </span>
                    <span className="inline-flex shrink-0 items-center gap-1.5 text-[11px] text-muted-foreground">
                      <span
                        aria-hidden="true"
                        className={`h-1.5 w-1.5 rounded-full ${
                          selectedAccount.status === 'ACTIVE'
                            ? 'bg-[var(--status-healthy-fg)]'
                            : 'bg-muted-foreground/40'
                        }`}
                      />
                      {selectedAccount.status === 'ACTIVE' ? 'Active' : 'Inactive'}
                    </span>
                  </>
                ) : isTransformMode ? (
                  <span className="text-[11px] text-muted-foreground">
                    {partnerAccounts.length === 0
                      ? 'Create a partner account so webhooks receive metadata.account_id.'
                      : 'Select or create an account for webhook metadata.account_id.'}
                  </span>
                ) : (
                  <span className="font-mono text-[11px] text-muted-foreground">
                    Partner-level (raw passthrough — no account)
                  </span>
                )}
              </div>
            </div>
          </div>

          {conflicts.length > 0 ? (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-md border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3.5 py-2.5 text-xs text-[var(--status-warning-fg)]"
            >
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <div className="space-y-0.5">
                <p className="font-medium">
                  Conflicts with active route &ldquo;{conflicts[0]?.name}&rdquo;
                </p>
                <p className="opacity-90">
                  Differentiate by ISA/GS headers, document type, or content match rule.
                </p>
              </div>
            </div>
          ) : null}
        </FormSection>

        <FormSection title="Processing & Destination">
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2 md:items-start">
            <div className="flex flex-col items-start gap-2">
              <Label>Action</Label>
              <SegmentedRadioGroup
                ariaLabel="Processing mode"
                options={PROCESSING_MODE_OPTIONS}
                value={processingMode}
                disabled={isPending}
                onChange={(nextMode) => {
                  setProcessingMode(nextMode);
                  setTargetId('');
                  if (nextMode === ProcessingMode.PASSTHROUGH) {
                    setRuleForm((prev) => ({ ...prev, enabled: false }));
                  } else if (partnerAccountId === NO_ACCOUNT_VALUE) {
                    setPartnerAccountId(partnerAccounts[0]?.id ?? '');
                  }
                }}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="inb_dest">
                {processingMode === ProcessingMode.TRANSFORM ? 'Webhook *' : 'Target Connection *'}
              </Label>
              <Select value={targetId} onValueChange={setTargetId} disabled={isPending}>
                <SelectTrigger id="inb_dest">
                  <SelectValue
                    placeholder={
                      destinations.length === 0
                        ? processingMode === ProcessingMode.TRANSFORM
                          ? 'No webhooks configured yet'
                          : 'No AS2 or SFTP connections available'
                        : processingMode === ProcessingMode.TRANSFORM
                          ? 'Select webhook'
                          : 'Select AS2 or SFTP connection'
                    }
                  />
                </SelectTrigger>
                <SelectContent>
                  {destinations.map((d) => (
                    <SelectItem key={d.id} value={d.id}>
                      {d.type === DestinationType.WEBHOOK
                        ? d.subtitle
                          ? `${d.name} (${d.subtitle})`
                          : d.name
                        : `${d.type} · ${d.name}`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {processingMode === ProcessingMode.TRANSFORM ? (
              <div className="flex flex-col items-start gap-2 md:col-span-2">
                <Label id="inb_webhook_format_label">Webhook Payload Format</Label>
                <SegmentedRadioGroup
                  ariaLabelledBy="inb_webhook_format_label"
                  options={WEBHOOK_PAYLOAD_FORMAT_OPTIONS.map((opt) => ({
                    value: opt.value,
                    label: opt.shortLabel,
                  }))}
                  value={webhookPayloadFormat}
                  disabled={isPending}
                  onChange={setWebhookPayloadFormat}
                />
                <p className="text-xs text-muted-foreground">
                  Choose whether transformed webhooks deliver segment-level EDI JSON or normalized
                  Canonical Business JSON.
                </p>
              </div>
            ) : null}
          </div>
        </FormSection>

        <FunctionalAckOverrideSection
          partnerName={partner.name}
          partnerDefaultAckMode={partnerDefaultAckMode}
          value={functionalAckValue}
          onChange={setFunctionalAckValue}
          disabled={isPending}
        />

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button type="button" variant="outline" size="sm" onClick={onBack} disabled={isPending}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isPending}>
            {isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            {isEdit ? 'Save Changes' : 'Create Route'}
          </Button>
        </div>
      </form>
    </div>
  );
}
