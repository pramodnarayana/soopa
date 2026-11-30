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
import { useMemo, useState } from 'react';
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
  type ContentMatchRulePayload,
  DestinationType,
  Direction,
  type InboundRouteItem,
  ProcessingMode,
  SEGMENT_RULE_PRESETS,
} from '../types';
import { EDI_DOCUMENT_TYPES, findConflictsForDraft } from '../utils/routeRules';

const CUSTOM_DOC_VALUE = '__custom__';
const NO_ACCOUNT_VALUE = '__ALL_ACCOUNTS__';
const JSONPATH_PRESET_ID = '__JSONPATH__';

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

interface ContentRuleFormState {
  readonly enabled: boolean;
  readonly presetId: string;
  readonly segment: string;
  readonly qualifierElement: string;
  readonly qualifierValue: string;
  readonly valueElement: string;
  readonly jsonPath: string;
  readonly equalsValue: string;
}

function resolveInitialRuleState(
  rule: ContentMatchRulePayload | null | undefined,
): ContentRuleFormState {
  const firstPreset = SEGMENT_RULE_PRESETS[0];
  if (!rule) {
    return {
      enabled: false,
      presetId: firstPreset.id,
      segment: firstPreset.segment,
      qualifierElement: firstPreset.qualifierElement,
      qualifierValue: firstPreset.defaultQualifierValue,
      valueElement: firstPreset.valueElement,
      jsonPath: '',
      equalsValue: '',
    };
  }
  if (rule.rule_type === 'JSONPATH') {
    return {
      enabled: true,
      presetId: JSONPATH_PRESET_ID,
      segment: firstPreset.segment,
      qualifierElement: firstPreset.qualifierElement,
      qualifierValue: firstPreset.defaultQualifierValue,
      valueElement: firstPreset.valueElement,
      jsonPath: rule.path,
      equalsValue: rule.equals,
    };
  }
  const matchedPreset = SEGMENT_RULE_PRESETS.find(
    (p) =>
      p.segment === rule.segment.toUpperCase() &&
      p.valueElement === rule.value_element.toUpperCase(),
  );
  return {
    enabled: true,
    presetId: matchedPreset?.id ?? firstPreset.id,
    segment: rule.segment,
    qualifierElement: rule.qualifier_element ?? '',
    qualifierValue: rule.qualifier_value ?? '',
    valueElement: rule.value_element,
    jsonPath: '',
    equalsValue: rule.equals,
  };
}

type ContentRuleBuildResult =
  | { readonly ok: true; readonly payload: ContentMatchRulePayload | null }
  | { readonly ok: false; readonly error: string };

function buildContentRulePayload(
  ruleForm: ContentRuleFormState,
  effectiveDocType: string,
): ContentRuleBuildResult {
  if (!ruleForm.enabled) {
    return { ok: true, payload: null };
  }
  const trimmedEquals = ruleForm.equalsValue.trim();
  if (!trimmedEquals) {
    return { ok: false, error: 'Enter the expected match value for the content rule.' };
  }
  if (ruleForm.presetId === JSONPATH_PRESET_ID) {
    const trimmedPath = ruleForm.jsonPath.trim();
    if (!trimmedPath.startsWith('$')) {
      return { ok: false, error: 'JSONPath expression must start with "$".' };
    }
    return {
      ok: true,
      payload: {
        rule_type: 'JSONPATH',
        transaction_type: effectiveDocType,
        path: trimmedPath,
        equals: trimmedEquals,
      },
    };
  }
  const trimmedSeg = ruleForm.segment.trim().toUpperCase();
  const trimmedValEl = ruleForm.valueElement.trim().toUpperCase();
  const trimmedQualEl = ruleForm.qualifierElement.trim().toUpperCase();
  const trimmedQualVal = ruleForm.qualifierValue.trim();
  if (!trimmedSeg || !trimmedValEl) {
    return { ok: false, error: 'Segment tag and value element are required.' };
  }
  if (Boolean(trimmedQualEl) !== Boolean(trimmedQualVal)) {
    return {
      ok: false,
      error: 'Provide both Qualifier Element and Qualifier Value, or leave both empty.',
    };
  }
  return {
    ok: true,
    payload: {
      rule_type: 'SEGMENT_QUALIFIER',
      transaction_type: effectiveDocType,
      segment: trimmedSeg,
      qualifier_element: trimmedQualEl || null,
      qualifier_value: trimmedQualVal || null,
      value_element: trimmedValEl,
      equals: trimmedEquals,
    },
  };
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

  const [name, setName] = useState(existingRoute?.name ?? '');
  const [nameTouched, setNameTouched] = useState(isEdit);
  const [partnerAccountId, setPartnerAccountId] = useState(
    existingRoute?.partner_account_id ?? NO_ACCOUNT_VALUE,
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

  const [processingMode, setProcessingMode] = useState<ProcessingMode>(
    existingRoute?.processing_mode ?? ProcessingMode.TRANSFORM,
  );
  const [active, setActive] = useState(existingRoute?.active ?? true);
  const [targetId, setTargetId] = useState(resolveInitialTargetId(existingRoute));

  const effectiveDocType =
    docPreset === CUSTOM_DOC_VALUE ? customDocCode.trim().toUpperCase() || '*' : docPreset;

  const resolvedAccountId = partnerAccountId !== NO_ACCOUNT_VALUE ? partnerAccountId : null;

  const selectedAccount = useMemo(
    () =>
      resolvedAccountId ? (partnerAccounts.find((a) => a.id === resolvedAccountId) ?? null) : null,
    [partnerAccounts, resolvedAccountId],
  );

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

  const handleSelectRulePreset = (presetId: string) => {
    if (presetId === JSONPATH_PRESET_ID) {
      setRuleForm((prev) => ({ ...prev, presetId }));
      return;
    }
    const preset = SEGMENT_RULE_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    setRuleForm((prev) => ({
      ...prev,
      presetId: preset.id,
      segment: preset.segment,
      qualifierElement: preset.qualifierElement,
      qualifierValue: preset.defaultQualifierValue,
      valueElement: preset.valueElement,
    }));
  };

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
            webhook_id: dest.type === DestinationType.WEBHOOK ? dest.id : null,
            as2_connection_id: dest.type === DestinationType.AS2 ? dest.id : null,
            sftp_connection_id: dest.type === DestinationType.SFTP ? dest.id : null,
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
          webhook_id: dest.type === DestinationType.WEBHOOK ? dest.id : undefined,
          as2_connection_id: dest.type === DestinationType.AS2 ? dest.id : undefined,
          sftp_connection_id: dest.type === DestinationType.SFTP ? dest.id : undefined,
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
                <div className="space-y-3 border-t border-border pt-4">
                  <div className="flex items-center justify-between gap-4">
                    <Label
                      htmlFor="inb_content_rule_toggle"
                      className="cursor-pointer text-xs font-medium"
                    >
                      Content Match Rule
                    </Label>
                    <Switch
                      id="inb_content_rule_toggle"
                      checked={ruleForm.enabled}
                      onCheckedChange={(checked) =>
                        setRuleForm((prev) => ({ ...prev, enabled: checked }))
                      }
                      disabled={isPending}
                    />
                  </div>

                  {ruleForm.enabled ? (
                    <div className="space-y-3.5 rounded-md border border-input bg-card p-3.5">
                      <div className="space-y-1.5">
                        <Label htmlFor="inb_rule_preset">Segment Rule Preset</Label>
                        <Select
                          value={ruleForm.presetId}
                          onValueChange={handleSelectRulePreset}
                          disabled={isPending}
                        >
                          <SelectTrigger id="inb_rule_preset">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {SEGMENT_RULE_PRESETS.map((preset) => (
                              <SelectItem key={preset.id} value={preset.id}>
                                {preset.label}
                              </SelectItem>
                            ))}
                            <SelectItem value={JSONPATH_PRESET_ID}>
                              Advanced: Custom JSONPath Expression
                            </SelectItem>
                          </SelectContent>
                        </Select>
                      </div>

                      {ruleForm.presetId === JSONPATH_PRESET_ID ? (
                        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_jsonpath">JSONPath Expression *</Label>
                            <Input
                              id="inb_rule_jsonpath"
                              value={ruleForm.jsonPath}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, jsonPath: e.target.value }))
                              }
                              placeholder="$..N1[?(@.N101=='BT')].N104"
                              className="font-mono text-xs"
                              disabled={isPending}
                              required
                            />
                          </div>
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_jp_equals">Expected Value *</Label>
                            <Input
                              id="inb_rule_jp_equals"
                              value={ruleForm.equalsValue}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, equalsValue: e.target.value }))
                              }
                              placeholder="e.g. BLUEBUFFALO"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                              required
                            />
                          </div>
                        </div>
                      ) : (
                        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_seg">Segment *</Label>
                            <Input
                              id="inb_rule_seg"
                              value={ruleForm.segment}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, segment: e.target.value }))
                              }
                              placeholder="L11"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                              required
                            />
                          </div>
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_qual_el">Qual. Element</Label>
                            <Input
                              id="inb_rule_qual_el"
                              value={ruleForm.qualifierElement}
                              onChange={(e) =>
                                setRuleForm((prev) => ({
                                  ...prev,
                                  qualifierElement: e.target.value,
                                }))
                              }
                              placeholder="L1102"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                            />
                          </div>
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_qual_val">Qual. Value</Label>
                            <Input
                              id="inb_rule_qual_val"
                              value={ruleForm.qualifierValue}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, qualifierValue: e.target.value }))
                              }
                              placeholder="CR"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                            />
                          </div>
                          <div className="space-y-1.5">
                            <Label htmlFor="inb_rule_val_el">Value Element *</Label>
                            <Input
                              id="inb_rule_val_el"
                              value={ruleForm.valueElement}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, valueElement: e.target.value }))
                              }
                              placeholder="L1101"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                              required
                            />
                          </div>
                          <div className="col-span-2 space-y-1.5 sm:col-span-1">
                            <Label htmlFor="inb_rule_equals">Equals *</Label>
                            <Input
                              id="inb_rule_equals"
                              value={ruleForm.equalsValue}
                              onChange={(e) =>
                                setRuleForm((prev) => ({ ...prev, equalsValue: e.target.value }))
                              }
                              placeholder="BLUEBUFFALO"
                              className="font-mono text-xs uppercase"
                              disabled={isPending}
                              required
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  ) : null}
                </div>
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

              <div className="space-y-1.5">
                <Label htmlFor="inb_account">Account</Label>
                <Select
                  value={partnerAccountId}
                  onValueChange={setPartnerAccountId}
                  disabled={isPending}
                >
                  <SelectTrigger id="inb_account" className="bg-background">
                    <SelectValue placeholder="Select an account" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NO_ACCOUNT_VALUE}>All accounts</SelectItem>
                    {partnerAccounts.map((acct) => (
                      <SelectItem key={acct.id} value={acct.id}>
                        {acct.name} ({acct.account_id})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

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
                ) : (
                  <span className="font-mono text-[11px] text-muted-foreground">
                    Partner-level (all accounts)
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
              <div
                role="radiogroup"
                aria-label="Processing mode"
                className="inline-flex items-center rounded-md border border-border bg-muted/50 p-0.5"
              >
                {(
                  [
                    { value: ProcessingMode.TRANSFORM, label: 'Transform to JSON' },
                    { value: ProcessingMode.PASSTHROUGH, label: 'Raw Passthrough' },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    role="radio"
                    aria-checked={processingMode === opt.value}
                    disabled={isPending}
                    onClick={() => {
                      setProcessingMode(opt.value);
                      setTargetId('');
                      if (opt.value === ProcessingMode.PASSTHROUGH) {
                        setRuleForm((prev) => ({ ...prev, enabled: false }));
                      }
                    }}
                    className={`rounded px-3.5 py-1.5 text-xs font-medium transition-colors ${
                      processingMode === opt.value
                        ? 'bg-background text-foreground shadow-2xs'
                        : 'text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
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
            {isEdit ? 'Save Changes' : 'Create Route'}
          </Button>
        </div>
      </form>
    </div>
  );
}
