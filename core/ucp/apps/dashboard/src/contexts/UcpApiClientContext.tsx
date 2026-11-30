import React, { createContext, useContext, useLayoutEffect, useMemo, useRef } from 'react';
import { createScopedUcpApiClient, type UcpApiClientPort } from '../lib/api-client';

interface UcpApiClientContextValue {
  readonly client: UcpApiClientPort;
  readonly onUnauthorized?: () => void;
  readonly onSignOut?: () => void;
}

const UcpApiClientContext = createContext<UcpApiClientContextValue | null>(null);

export interface UcpApiClientProviderProps {
  readonly token: string | null;
  readonly onUnauthorized?: () => void;
  readonly onSignOut?: () => void;
  readonly clientOverride?: UcpApiClientPort;
  readonly children: React.ReactNode;
}

export function UcpApiClientProvider({
  token,
  onUnauthorized,
  onSignOut,
  clientOverride,
  children,
}: UcpApiClientProviderProps) {
  const tokenRef = useRef<string | null>(token);
  const onUnauthorizedRef = useRef<(() => void) | undefined>(onUnauthorized);
  const onSignOutRef = useRef<(() => void) | undefined>(onSignOut);

  useLayoutEffect(() => {
    tokenRef.current = token;
    onUnauthorizedRef.current = onUnauthorized;
    onSignOutRef.current = onSignOut;
  }, [token, onUnauthorized, onSignOut]);

  const contextValue = useMemo<UcpApiClientContextValue>(() => {
    const client =
      clientOverride ??
      createScopedUcpApiClient({
        getToken: () => tokenRef.current,
        onUnauthorized: () => onUnauthorizedRef.current?.(),
      });
    return {
      client,
      onUnauthorized: () => onUnauthorizedRef.current?.(),
      onSignOut: () => onSignOutRef.current?.(),
    };
  }, [clientOverride]);

  return (
    <UcpApiClientContext.Provider value={contextValue}>{children}</UcpApiClientContext.Provider>
  );
}

export function useUcpApiClient(): UcpApiClientPort {
  const ctx = useContext(UcpApiClientContext);
  if (!ctx) {
    throw new Error('useUcpApiClient must be used inside <UcpApiClientProvider>.');
  }
  return ctx.client;
}

export function useOnUnauthorized(): (() => void) | undefined {
  return useContext(UcpApiClientContext)?.onUnauthorized;
}

export function useOnSignOut(): (() => void) | undefined {
  return useContext(UcpApiClientContext)?.onSignOut;
}
