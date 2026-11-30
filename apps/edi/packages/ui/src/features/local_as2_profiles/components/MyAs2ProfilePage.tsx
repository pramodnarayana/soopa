import { Button } from '@soopa/ui/components/ui/button';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@soopa/ui/components/ui/tabs';
import { KeyRound, Loader2, Plus, Server, Share2, SlidersHorizontal } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import {
  useInitializeAs2StationsMutation,
  useLocalAs2ProfilesQuery,
} from '../api/localAs2ProfileHooks';
import { buildStationSummaryDescription } from '../localAs2ProfileHelpers';
import { evaluateCertificateExpiry, type PartnerEnvironment } from '../types';
import { As2CapabilitiesCard } from './As2CapabilitiesCard';
import { ExportAs2ConfigDialog } from './ExportAs2ConfigDialog';
import { StationCertificatesPanel } from './StationCertificatesPanel';
import { StationDetailsPanel } from './StationDetailsPanel';
import { StationEnvironmentSwitch } from './StationEnvironmentSwitch';

type SectionTab = 'station' | 'certificates' | 'capabilities';

interface UnderlineIndicator {
  readonly left: number;
  readonly width: number;
  readonly ready: boolean;
}

export interface MyAs2ProfilePageProps {
  readonly initialStation?: string;
  readonly onAddCustomStation?: (environment: PartnerEnvironment) => void;
  readonly onNewCertificate?: (profileId: string, stationKey: string) => void;
}

export function MyAs2ProfilePage({
  initialStation,
  onAddCustomStation,
  onNewCertificate,
}: MyAs2ProfilePageProps = {}) {
  const { toast } = useToast();
  const { data: rawProfiles, isLoading, error, refetch } = useLocalAs2ProfilesQuery();
  const profiles = useMemo(() => rawProfiles ?? [], [rawProfiles]);
  const initializeStationsMutation = useInitializeAs2StationsMutation();

  const [selectedStation, setSelectedStation] = useState<string>(initialStation || 'PROD');
  const [activeSection, setActiveSection] = useState<SectionTab>('station');
  const [exportProfileId, setExportProfileId] = useState<string | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');

  // Smooth sliding underline indicator refs & measurement
  const tabListRef = useRef<HTMLDivElement | null>(null);
  const tabTriggerRefs = useRef<Partial<Record<SectionTab, HTMLButtonElement | null>>>({});
  const [indicator, setIndicator] = useState<UnderlineIndicator>({
    left: 0,
    width: 0,
    ready: false,
  });

  const primaryProdProfile = useMemo(
    () =>
      profiles.find((p) => p.environment === 'PROD' && p.is_default) ??
      profiles.find((p) => p.environment === 'PROD'),
    [profiles],
  );

  const primaryTestProfile = useMemo(
    () =>
      profiles.find((p) => p.environment === 'TEST' && p.is_default) ??
      profiles.find((p) => p.environment === 'TEST'),
    [profiles],
  );

  const additionalProfiles = useMemo(
    () =>
      profiles.filter((p) => p.id !== primaryProdProfile?.id && p.id !== primaryTestProfile?.id),
    [profiles, primaryProdProfile?.id, primaryTestProfile?.id],
  );

  const effectiveSelectedStation = useMemo(() => {
    if (selectedStation === 'PROD' || selectedStation === 'TEST') return selectedStation;
    return additionalProfiles.some((p) => p.id === selectedStation) ? selectedStation : 'PROD';
  }, [selectedStation, additionalProfiles]);

  const activeProfile = useMemo(() => {
    if (effectiveSelectedStation === 'PROD') return primaryProdProfile;
    if (effectiveSelectedStation === 'TEST') return primaryTestProfile;
    return additionalProfiles.find((p) => p.id === effectiveSelectedStation) ?? primaryProdProfile;
  }, [effectiveSelectedStation, primaryProdProfile, primaryTestProfile, additionalProfiles]);

  const referenceProfile = primaryProdProfile ?? primaryTestProfile ?? profiles[0];
  const capabilities = activeProfile?.capabilities ?? referenceProfile?.capabilities;
  const stationSummary = useMemo(
    () => buildStationSummaryDescription(activeProfile),
    [activeProfile],
  );

  const handleRetry = () => {
    void refetch();
  };

  const handleInitializeStations = () => {
    initializeStationsMutation.mutate(undefined, {
      onSuccess: () => {
        toast({ title: 'AS2 stations initialized', variant: 'success' });
      },
      onError: (err) => {
        toast({
          title: 'Failed to initialize AS2 stations',
          description: err instanceof Error ? err.message : String(err),
          variant: 'destructive',
        });
      },
    });
  };

  const measureIndicator = useCallback(() => {
    const activeEl = tabTriggerRefs.current[activeSection];
    if (!activeEl) return;
    setIndicator({
      left: activeEl.offsetLeft,
      width: activeEl.offsetWidth,
      ready: true,
    });
  }, [activeSection]);

  useLayoutEffect(() => {
    measureIndicator();
  }, [measureIndicator, isLoading, profiles.length, activeProfile?.has_rollover_cert]);

  useEffect(() => {
    const listEl = tabListRef.current;
    if (!listEl || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => measureIndicator());
    observer.observe(listEl);
    return () => observer.disconnect();
  }, [measureIndicator]);

  const certAttentionDot = useMemo(() => {
    if (!activeProfile) return null;
    const expiry = evaluateCertificateExpiry(activeProfile.cert_not_after);
    if (expiry.severity === 'critical') return 'bg-[var(--status-critical-fg)]';
    if (expiry.severity === 'warning' || activeProfile.has_rollover_cert) {
      return 'bg-[var(--status-warning-fg)]';
    }
    return null;
  }, [activeProfile]);

  const certCount = activeProfile ? (activeProfile.has_rollover_cert ? 2 : 1) : 0;
  const controlsDisabled = isLoading || Boolean(error);

  return (
    <div className="flex flex-col gap-5 pb-10">
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {liveAnnouncement}
      </div>

      {/* Invariant Header Chrome: Every control stays permanently mounted in the exact same slot */}
      <PageHeader
        title="My AS2 Profile"
        description={
          stationSummary ? (
            <span className="font-mono text-xs">{stationSummary}</span>
          ) : (
            'Manage your local AS2 stations, X.509 certificates, and supported protocol capabilities.'
          )
        }
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <StationEnvironmentSwitch
              selectedStation={effectiveSelectedStation}
              onSelectStation={setSelectedStation}
              primaryProdProfile={primaryProdProfile}
              primaryTestProfile={primaryTestProfile}
              additionalProfiles={additionalProfiles}
              disabled={controlsDisabled}
            />

            <span aria-hidden="true" className="hidden h-5 w-px bg-border sm:block" />

            {onAddCustomStation ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={controlsDisabled}
                onClick={() =>
                  onAddCustomStation(effectiveSelectedStation === 'TEST' ? 'TEST' : 'PROD')
                }
              >
                <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                Add Custom Station
              </Button>
            ) : null}

            <Button
              type="button"
              size="sm"
              disabled={controlsDisabled || !activeProfile}
              onClick={() => {
                if (activeProfile) setExportProfileId(activeProfile.id);
              }}
            >
              <Share2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Export &amp; Share
            </Button>
          </div>
        }
      />

      {isLoading ? (
        <div className="space-y-6">
          <div className="flex items-center gap-7 border-b border-border pb-3">
            <Skeleton className="h-5 w-20 rounded-sm" />
            <Skeleton className="h-5 w-24 rounded-sm" />
            <Skeleton className="h-5 w-24 rounded-sm" />
          </div>
          <Skeleton className="h-60 rounded-lg" />
        </div>
      ) : error ? (
        <div
          role="alert"
          className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-center"
        >
          <p className="text-sm font-medium text-destructive">
            Failed to load AS2 profile: {error.message}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={handleRetry}>
            Retry
          </Button>
        </div>
      ) : !activeProfile ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-lg border border-border bg-card px-6 py-12 text-center shadow-2xs">
          <Server aria-hidden="true" className="h-6 w-6 text-muted-foreground" />
          <p className="text-sm font-medium text-foreground">
            {effectiveSelectedStation === 'TEST'
              ? 'Test AS2 station is not initialized'
              : 'AS2 stations are not initialized'}
          </p>
          <Button
            type="button"
            size="sm"
            disabled={initializeStationsMutation.isPending}
            onClick={handleInitializeStations}
          >
            {initializeStationsMutation.isPending ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : (
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            )}
            Initialize AS2 Stations
          </Button>
        </div>
      ) : (
        <Tabs
          value={activeSection}
          onValueChange={(value) => setActiveSection(value as SectionTab)}
          className="space-y-5"
        >
          <TabsList
            ref={tabListRef}
            className="relative flex h-auto w-full items-center justify-start gap-7 rounded-none border-b border-border bg-transparent p-0"
          >
            <TabsTrigger
              ref={(el) => {
                tabTriggerRefs.current.station = el;
              }}
              value="station"
              className="relative flex items-center gap-2 rounded-none border-none bg-transparent px-0.5 pt-1 pb-3 text-sm font-medium text-muted-foreground shadow-none transition-colors duration-150 hover:text-foreground data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
            >
              <Server aria-hidden="true" className="h-4 w-4" />
              Station
            </TabsTrigger>

            <TabsTrigger
              ref={(el) => {
                tabTriggerRefs.current.certificates = el;
              }}
              value="certificates"
              className="relative flex items-center gap-2 rounded-none border-none bg-transparent px-0.5 pt-1 pb-3 text-sm font-medium text-muted-foreground shadow-none transition-colors duration-150 hover:text-foreground data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
            >
              <KeyRound aria-hidden="true" className="h-4 w-4" />
              Certificates
              <span className="font-mono text-xs tabular-nums text-muted-foreground">
                {certCount}
              </span>
              {certAttentionDot ? (
                <span
                  aria-hidden="true"
                  className={`h-1.5 w-1.5 rounded-full ${certAttentionDot}`}
                />
              ) : null}
            </TabsTrigger>

            <TabsTrigger
              ref={(el) => {
                tabTriggerRefs.current.capabilities = el;
              }}
              value="capabilities"
              className="relative flex items-center gap-2 rounded-none border-none bg-transparent px-0.5 pt-1 pb-3 text-sm font-medium text-muted-foreground shadow-none transition-colors duration-150 hover:text-foreground data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
            >
              <SlidersHorizontal aria-hidden="true" className="h-4 w-4" />
              Capabilities
            </TabsTrigger>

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
          </TabsList>

          <TabsContent value="station" className="mt-0 focus-visible:outline-none">
            <StationDetailsPanel
              key={activeProfile.id}
              profile={activeProfile}
              onCopied={setLiveAnnouncement}
              onDeleted={() => setSelectedStation('PROD')}
            />
          </TabsContent>

          <TabsContent value="certificates" className="mt-0 focus-visible:outline-none">
            <StationCertificatesPanel
              key={activeProfile.id}
              profile={activeProfile}
              onNewCertificate={
                onNewCertificate
                  ? (p) => onNewCertificate(p.id, effectiveSelectedStation)
                  : undefined
              }
              onCopied={setLiveAnnouncement}
            />
          </TabsContent>

          <TabsContent value="capabilities" className="mt-0 focus-visible:outline-none">
            {capabilities ? <As2CapabilitiesCard capabilities={capabilities} /> : null}
          </TabsContent>
        </Tabs>
      )}

      <ExportAs2ConfigDialog
        profileId={exportProfileId}
        open={exportProfileId !== null}
        onOpenChange={(open) => {
          if (!open) setExportProfileId(null);
        }}
      />
    </div>
  );
}
