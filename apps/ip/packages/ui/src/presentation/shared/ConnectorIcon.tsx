import { cn } from '@soopa/ui';
import { Cloud, CreditCard, Globe, Layers, Server, Webhook, Zap } from 'lucide-react';
import React, { useState } from 'react';
import { CatalogAppCategory, ConnectorRuntimeArchitecture } from '../../domain/enums';
import { useOptionalIpWorkspace } from '../../provider/IpRepositoriesContext';
import { buildBuiltinConnectorIconPath, resolveConnectorBrandMark } from './connector-brand-marks';

export type ConnectorIconSize = 'xs' | 'sm' | 'md' | 'lg';

export interface ConnectorIconProps {
  readonly appId?: string | null;
  readonly displayName?: string | null;
  readonly iconUrl?: string | null;
  readonly assetBaseUrl?: string | null;
  readonly category?: string | null;
  readonly runtimeArchitecture?: string | null;
  readonly size?: ConnectorIconSize;
  readonly label?: string;
  readonly className?: string;
}

interface SizeToken {
  readonly container: string;
  readonly graphic: string;
  readonly fallbackIcon: string;
  readonly monogram: string;
  readonly imgPx: number;
}

const SAFE_ICON_URL_PATTERN = /^\/(?!\/)[a-zA-Z0-9._/-]+\.(?:svg|png|webp)$/;

const SIZE_TOKENS: Readonly<Record<ConnectorIconSize, SizeToken>> = {
  xs: {
    container: 'h-5 w-5 rounded-md',
    graphic: 'h-3.5 w-3.5',
    fallbackIcon: 'h-3 w-3',
    monogram: 'text-[9px] font-bold tracking-tight',
    imgPx: 14,
  },
  sm: {
    container: 'h-7 w-7 rounded-lg',
    graphic: 'h-4.5 w-4.5',
    fallbackIcon: 'h-3.5 w-3.5',
    monogram: 'text-[10px] font-bold tracking-tight',
    imgPx: 18,
  },
  md: {
    container: 'h-11 w-11 rounded-xl',
    graphic: 'h-7 w-7',
    fallbackIcon: 'h-5 w-5',
    monogram: 'text-xs font-bold tracking-tight',
    imgPx: 28,
  },
  lg: {
    container: 'h-12 w-12 rounded-2xl',
    graphic: 'h-8 w-8',
    fallbackIcon: 'h-6 w-6',
    monogram: 'text-sm font-bold tracking-tight',
    imgPx: 32,
  },
};

const MONOGRAM_TINTS: readonly string[] = [
  'bg-blue-500/12 text-blue-700 ring-blue-500/25 dark:bg-blue-400/15 dark:text-blue-300 dark:ring-blue-400/25',
  'bg-emerald-500/12 text-emerald-700 ring-emerald-500/25 dark:bg-emerald-400/15 dark:text-emerald-300 dark:ring-emerald-400/25',
  'bg-violet-500/12 text-violet-700 ring-violet-500/25 dark:bg-violet-400/15 dark:text-violet-300 dark:ring-violet-400/25',
  'bg-amber-500/12 text-amber-800 ring-amber-500/25 dark:bg-amber-400/15 dark:text-amber-300 dark:ring-amber-400/25',
  'bg-teal-500/12 text-teal-700 ring-teal-500/25 dark:bg-teal-400/15 dark:text-teal-300 dark:ring-teal-400/25',
  'bg-indigo-500/12 text-indigo-700 ring-indigo-500/25 dark:bg-indigo-400/15 dark:text-indigo-300 dark:ring-indigo-400/25',
];

function computeStableHash(seed: string): number {
  let hash = 0;
  for (let i = 0; i < seed.length; i += 1) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return hash;
}

/**
 * Defense-in-depth URL guard: allows only safe same-origin root-relative image paths
 * (.svg, .png, .webp) and rejects external schemes, protocol-relative URLs, and path traversal.
 */
export function sanitizeConnectorIconUrl(rawUrl?: string | null): string | null {
  if (!rawUrl) {
    return null;
  }
  const trimmed = rawUrl.trim();
  if (!trimmed || !SAFE_ICON_URL_PATTERN.test(trimmed)) {
    return null;
  }
  if (trimmed.split('/').includes('..')) {
    return null;
  }
  return trimmed;
}

/**
 * Prepends an optional subpath assetBaseUrl (e.g. '/console') to a sanitized root-relative path.
 */
export function resolveConnectorAssetUrl(iconPath: string, assetBaseUrl?: string | null): string {
  const normalizedBase = assetBaseUrl?.trim().replace(/\/+$/, '') ?? '';
  if (!normalizedBase || !normalizedBase.startsWith('/') || normalizedBase.startsWith('//')) {
    return iconPath;
  }
  if (normalizedBase.split('/').includes('..')) {
    return iconPath;
  }
  return `${normalizedBase}${iconPath}`;
}

export function deriveConnectorMonogram(
  displayName?: string | null,
  appId?: string | null,
): string | null {
  const source = (displayName?.trim() || appId?.trim() || '').replace(/[^a-zA-Z0-9\s_-]/g, ' ');
  const tokens = source
    .split(/[\s_-]+/)
    .map((part) => part.trim())
    .filter(Boolean);
  if (tokens.length === 0) {
    return null;
  }
  if (tokens.length === 1) {
    return tokens[0].slice(0, 2).toUpperCase();
  }
  return `${tokens[0][0]}${tokens[1][0]}`.toUpperCase();
}

function renderCategoryFallbackIcon(
  category: string | null | undefined,
  runtimeArchitecture: string | null | undefined,
  className: string,
): React.JSX.Element {
  const cat = category?.toUpperCase();
  const arch = runtimeArchitecture?.toUpperCase();

  if (cat === CatalogAppCategory.BILLING) {
    return <CreditCard aria-hidden="true" className={className} />;
  }
  if (cat === CatalogAppCategory.CRM) {
    return <Cloud aria-hidden="true" className={className} />;
  }
  if (cat === CatalogAppCategory.STORAGE || arch === ConnectorRuntimeArchitecture.NATIVE_PROTOCOL) {
    return <Server aria-hidden="true" className={className} />;
  }
  if (
    cat === CatalogAppCategory.SANDBOX ||
    arch === ConnectorRuntimeArchitecture.NATIVE_SIMULATOR
  ) {
    return <Zap aria-hidden="true" className={className} />;
  }
  if (cat === CatalogAppCategory.API || arch === ConnectorRuntimeArchitecture.GENERIC_HTTP) {
    return <Globe aria-hidden="true" className={className} />;
  }
  if (cat === CatalogAppCategory.MESSAGING) {
    return <Webhook aria-hidden="true" className={className} />;
  }
  return <Layers aria-hidden="true" className={className} />;
}

/**
 * Standardized enterprise connector mark badge with 3-tier resolution:
 * 1. Sanitized custom/dynamic `iconUrl` rendered via `<img>` with explicit dimensions and `onError` recovery.
 * 2. Bundled SSOT inline SVG brand/protocol mark matched by `appId` (short-circuits default built-in paths for 0 HTTP overhead).
 * 3. Deterministic tinted squircle monogram or semantic category icon fallback.
 */
export function ConnectorIcon({
  appId,
  displayName,
  iconUrl,
  assetBaseUrl,
  category,
  runtimeArchitecture,
  size = 'md',
  label,
  className,
}: ConnectorIconProps): React.JSX.Element {
  const workspace = useOptionalIpWorkspace();
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const tokens = SIZE_TOKENS[size];

  const sanitizedUrl = sanitizeConnectorIconUrl(iconUrl);
  const brandMark = resolveConnectorBrandMark(appId);
  const isDefaultBuiltinPath = Boolean(
    brandMark && sanitizedUrl && appId && sanitizedUrl === buildBuiltinConnectorIconPath(appId),
  );
  const effectiveAssetBaseUrl = assetBaseUrl ?? workspace?.assetBaseUrl ?? null;
  const resolvedSrc = sanitizedUrl
    ? resolveConnectorAssetUrl(sanitizedUrl, effectiveAssetBaseUrl)
    : null;
  const shouldRenderCustomImage = Boolean(
    resolvedSrc && !isDefaultBuiltinPath && failedUrl !== resolvedSrc,
  );

  const accessibilityProps = label
    ? { role: 'img' as const, 'aria-label': label }
    : { 'aria-hidden': true as const };

  // Tier 1: Custom or dynamic manifest iconUrl on a crisp dark-mode-safe light surface
  if (shouldRenderCustomImage && resolvedSrc) {
    return (
      <span
        {...accessibilityProps}
        data-connector-icon-tier="image"
        className={cn(
          'inline-flex shrink-0 items-center justify-center overflow-hidden bg-white dark:bg-zinc-50 ring-1 ring-border/80 shadow-2xs select-none',
          tokens.container,
          className,
        )}
      >
        <img
          src={resolvedSrc}
          alt=""
          width={tokens.imgPx}
          height={tokens.imgPx}
          loading="lazy"
          decoding="async"
          onError={() => setFailedUrl(resolvedSrc)}
          className={cn('object-contain', tokens.graphic)}
        />
      </span>
    );
  }

  // Tier 2: Bundled SSOT vector brand/protocol mark with semantic surface styling
  if (brandMark) {
    return (
      <span
        {...accessibilityProps}
        data-connector-icon-tier="bundled"
        data-connector-icon-kind={brandMark.kind}
        className={cn(
          'inline-flex shrink-0 items-center justify-center overflow-hidden select-none',
          tokens.container,
          brandMark.surfaceClass,
          className,
        )}
      >
        {brandMark.render(tokens.graphic)}
      </span>
    );
  }

  // Tier 3: Deterministic tinted squircle with 2-letter monogram or category icon
  const monogram = deriveConnectorMonogram(displayName, appId);
  const tintSeed = (
    appId?.trim() ||
    displayName?.trim() ||
    category?.trim() ||
    'connector'
  ).toLowerCase();
  const tintClass = MONOGRAM_TINTS[computeStableHash(tintSeed) % MONOGRAM_TINTS.length];

  return (
    <span
      {...accessibilityProps}
      data-connector-icon-tier="fallback"
      className={cn(
        'inline-flex shrink-0 items-center justify-center ring-1 shadow-2xs select-none',
        tokens.container,
        tintClass,
        className,
      )}
    >
      {monogram ? (
        <span className={cn('leading-none', tokens.monogram)}>{monogram}</span>
      ) : (
        renderCategoryFallbackIcon(category, runtimeArchitecture, tokens.fallbackIcon)
      )}
    </span>
  );
}
