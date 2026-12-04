import {
  FetchHttpClientAdapter,
  type HttpRequestOptions,
  type QueryParamsRecord,
  StructuredJsonLoggerAdapter,
  unwrapOrThrow,
} from '@soopa/ui';
import React, { createContext, useContext, useLayoutEffect, useMemo, useRef } from 'react';

export interface EdiNetworkRequestConfig {
  readonly params?: QueryParamsRecord;
  readonly headers?: HeadersInit;
  readonly signal?: AbortSignal;
  readonly timeoutMs?: number;
}

export interface EdiNetworkApi {
  readonly get: <T = unknown>(
    url: string,
    config?: EdiNetworkRequestConfig,
  ) => Promise<{ data: T }>;
  readonly post: <T = unknown>(
    url: string,
    data?: unknown,
    config?: EdiNetworkRequestConfig,
  ) => Promise<{ data: T }>;
  readonly put: <T = unknown>(
    url: string,
    data?: unknown,
    config?: EdiNetworkRequestConfig,
  ) => Promise<{ data: T }>;
  readonly patch: <T = unknown>(
    url: string,
    data?: unknown,
    config?: EdiNetworkRequestConfig,
  ) => Promise<{ data: T }>;
  readonly delete: <T = unknown>(
    url: string,
    config?: EdiNetworkRequestConfig,
  ) => Promise<{ data: T }>;
}

function toHttpOptions(config?: EdiNetworkRequestConfig): HttpRequestOptions | undefined {
  if (!config) {
    return undefined;
  }
  return {
    params: config.params,
    headers: config.headers,
    signal: config.signal,
    timeoutMs: config.timeoutMs,
  };
}

interface DynamicAuthState {
  token?: string;
  onUnauthorized?: () => void;
}

function createEdiNetworkApi(
  baseUrl: string,
  hookName: string,
  tenantId: string | undefined,
  getToken: () => string | undefined,
  onUnauthorized: () => void,
): EdiNetworkApi {
  const client = new FetchHttpClientAdapter({
    baseUrl,
    getToken,
    logger: new StructuredJsonLoggerAdapter({
      bindings: { product: 'edi', context: hookName },
    }),
    onUnauthorized,
  });

  const resolveHttpOptions = (config?: EdiNetworkRequestConfig): HttpRequestOptions | undefined => {
    const baseOptions = toHttpOptions(config);
    if (!tenantId) {
      return baseOptions;
    }
    const mergedHeaders = new Headers(config?.headers);
    if (!mergedHeaders.has('x-tenant-id')) {
      mergedHeaders.set('x-tenant-id', tenantId);
    }
    return {
      ...baseOptions,
      headers: mergedHeaders,
    };
  };

  return {
    get: async <T = unknown>(url: string, config?: EdiNetworkRequestConfig) => ({
      data: unwrapOrThrow(await client.get<T>(url, resolveHttpOptions(config))),
    }),
    post: async <T = unknown>(url: string, data?: unknown, config?: EdiNetworkRequestConfig) => ({
      data: unwrapOrThrow(await client.post<T>(url, data, resolveHttpOptions(config))),
    }),
    put: async <T = unknown>(url: string, data?: unknown, config?: EdiNetworkRequestConfig) => ({
      data: unwrapOrThrow(await client.put<T>(url, data, resolveHttpOptions(config))),
    }),
    patch: async <T = unknown>(url: string, data?: unknown, config?: EdiNetworkRequestConfig) => ({
      data: unwrapOrThrow(await client.patch<T>(url, data, resolveHttpOptions(config))),
    }),
    delete: async <T = unknown>(url: string, config?: EdiNetworkRequestConfig) => ({
      data: unwrapOrThrow(await client.delete<T>(url, resolveHttpOptions(config))),
    }),
  };
}

/**
 * EDI network context backed directly by the centralized @soopa/ui FetchHttpClientAdapter
 * (eliminating duplicate fetch/AbortController plumbing while preserving EDI's { data: T } adapter shape).
 */
export function createNetworkContext(hookName: string) {
  const NetworkContext = createContext<EdiNetworkApi | null>(null);

  function Provider({
    children,
    baseUrl,
    token,
    tenantId,
    onUnauthorized,
  }: {
    children: React.ReactNode;
    baseUrl: string;
    token?: string;
    tenantId?: string;
    onUnauthorized?: () => void;
  }) {
    const authStateRef = useRef<DynamicAuthState>({
      token,
      onUnauthorized,
    });

    useLayoutEffect(() => {
      authStateRef.current = { token, onUnauthorized };
    }, [token, onUnauthorized]);

    const api = useMemo<EdiNetworkApi>(
      () =>
        createEdiNetworkApi(
          baseUrl,
          hookName,
          tenantId,
          () => authStateRef.current.token,
          () => authStateRef.current.onUnauthorized?.(),
        ),
      [baseUrl, tenantId],
    );

    return <NetworkContext.Provider value={api}>{children}</NetworkContext.Provider>;
  }

  function useNetwork(): EdiNetworkApi {
    const context = useContext(NetworkContext);
    if (!context) {
      throw new Error(`${hookName} must be used within its Provider`);
    }
    return context;
  }

  return { Provider, useNetwork };
}
