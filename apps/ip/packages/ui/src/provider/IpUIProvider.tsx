import {
  FetchHttpClientAdapter,
  type FrontendLoggerPort,
  StructuredJsonLoggerAdapter,
  TenantSessionProvider,
  useProductTheme,
} from '@soopa/ui';
import React, { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  HttpCatalogRepository,
  HttpConnectionEntityRepository,
  HttpConnectionRepository,
  HttpDashboardRepository,
  HttpGemRepository,
  HttpIntervalRepository,
  HttpMappingSpecRepository,
  HttpRecordRepository,
  HttpSimulatorRepository,
  HttpStitchRepository,
  HttpSyncRunRepository,
  HttpTraceRepository,
} from '../adapters/http';
import { hasIpCapability, type IpCapabilityValue } from '../domain/capabilities';
import { IP_PRODUCT_THEME_TOKEN } from '../domain/enums';
import { CommandPalette } from '../presentation/shared/CommandPalette';
import {
  type IpNavigationPort,
  type IpRepositoriesBundle,
  IpWorkspaceContext,
  type IpWorkspaceContextValue,
} from './IpRepositoriesContext';

export interface IpUIProviderProps {
  readonly baseUrl: string;
  /** Optional subpath prefix for static public assets (e.g. '/console') when deployed under a subpath. */
  readonly assetBaseUrl?: string;
  readonly tenantId: string;
  readonly tenantSlug?: string;
  readonly token?: string | null;
  readonly onUnauthorized?: () => void;
  readonly capabilities?: readonly string[];
  readonly isPlatformAdmin?: boolean;
  /** Optional brand accent preset (e.g. 'solar-yellow', 'emerald', 'indigo') or any #hex color. */
  readonly brandColor?: string | null;
  readonly repositories?: IpRepositoriesBundle;
  readonly logger?: FrontendLoggerPort;
  readonly navigation: IpNavigationPort;
  readonly children: React.ReactNode;
}

function createHttpRepositoriesBundle(
  baseUrl: string,
  getToken: () => string | null | undefined,
  onUnauthorized: () => void,
  logger: FrontendLoggerPort,
): IpRepositoriesBundle {
  const client = new FetchHttpClientAdapter({
    baseUrl,
    getToken,
    onUnauthorized,
    logger,
  });
  return {
    dashboard: new HttpDashboardRepository(client, logger),
    catalog: new HttpCatalogRepository(client, logger),
    connections: new HttpConnectionRepository(client, logger),
    entities: new HttpConnectionEntityRepository(client, logger),
    syncRuns: new HttpSyncRunRepository(client, logger),
    gem: new HttpGemRepository(client, logger),
    mappingSpecs: new HttpMappingSpecRepository(client, logger),
    stitches: new HttpStitchRepository(client, logger),
    traces: new HttpTraceRepository(client, logger),
    records: new HttpRecordRepository(client, logger),
    intervals: new HttpIntervalRepository(client, logger),
    simulator: new HttpSimulatorRepository(client, logger),
  };
}

const EMPTY_CAPABILITIES: readonly string[] = [];

export function IpUIProvider({
  baseUrl,
  assetBaseUrl,
  tenantId,
  tenantSlug = '',
  token,
  onUnauthorized,
  capabilities: rawCapabilities = EMPTY_CAPABILITIES,
  isPlatformAdmin = false,
  brandColor,
  repositories: injectedRepositories,
  logger: injectedLogger,
  navigation,
  children,
}: IpUIProviderProps) {
  useProductTheme(IP_PRODUCT_THEME_TOKEN, brandColor);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);

  const tokenRef = useRef(token);
  const onUnauthorizedRef = useRef(onUnauthorized);
  useLayoutEffect(() => {
    tokenRef.current = token;
    onUnauthorizedRef.current = onUnauthorized;
  }, [token, onUnauthorized]);

  const capabilities = useMemo<ReadonlySet<string>>(
    () => new Set(rawCapabilities),
    [rawCapabilities],
  );

  const hasCapability = useCallback(
    (capability: IpCapabilityValue | string): boolean =>
      hasIpCapability(capabilities, isPlatformAdmin, capability),
    [capabilities, isPlatformAdmin],
  );

  const logger = useMemo<FrontendLoggerPort>(
    () =>
      (injectedLogger ?? new StructuredJsonLoggerAdapter()).bind({
        product: 'ip',
        tenant_id: tenantId,
      }),
    [injectedLogger, tenantId],
  );

  const repositories = useMemo<IpRepositoriesBundle>(
    () =>
      injectedRepositories ??
      createHttpRepositoriesBundle(
        baseUrl,
        () => tokenRef.current,
        () => onUnauthorizedRef.current?.(),
        logger,
      ),
    [baseUrl, injectedRepositories, logger],
  );

  const openCommandPalette = useCallback(() => setCommandPaletteOpen(true), []);

  const contextValue = useMemo<IpWorkspaceContextValue>(
    () => ({
      baseUrl,
      assetBaseUrl,
      tenantId,
      tenantSlug,
      repositories,
      navigation,
      logger,
      openCommandPalette,
      capabilities,
      isPlatformAdmin,
      hasCapability,
    }),
    [
      baseUrl,
      assetBaseUrl,
      tenantId,
      tenantSlug,
      repositories,
      navigation,
      logger,
      openCommandPalette,
      capabilities,
      isPlatformAdmin,
      hasCapability,
    ],
  );

  return (
    <TenantSessionProvider tenantId={tenantId} token={token ?? ''}>
      <IpWorkspaceContext.Provider value={contextValue}>
        <div
          data-product-theme={IP_PRODUCT_THEME_TOKEN}
          className="min-h-full bg-background text-foreground antialiased"
        >
          {children}
          <CommandPalette
            open={commandPaletteOpen}
            onOpenChange={setCommandPaletteOpen}
            navigation={navigation}
          />
        </div>
      </IpWorkspaceContext.Provider>
    </TenantSessionProvider>
  );
}
