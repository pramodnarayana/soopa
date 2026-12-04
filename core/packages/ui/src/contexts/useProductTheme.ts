import { useEffect, useLayoutEffect } from 'react';
import {
  BRAND_ACCENT_CSS_VAR_KEYS,
  deriveBrandAccentTokens,
  type ThemeColorMode,
} from '../lib/brand-accent';

export interface ProductThemeRootTarget {
  readonly dataset: {
    productTheme?: string;
  };
  readonly classList?: {
    contains: (token: string) => boolean;
  };
  readonly style?: {
    getPropertyValue: (property: string) => string;
    setProperty: (property: string, value: string) => void;
    removeProperty: (property: string) => string;
  };
}

const useIsomorphicLayoutEffect = typeof document !== 'undefined' ? useLayoutEffect : useEffect;

function resolveRootColorMode(root: ProductThemeRootTarget): ThemeColorMode {
  return root.classList?.contains('dark') ? 'dark' : 'light';
}

function getForcedColorsMediaQuery(): MediaQueryList | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return null;
  }
  return window.matchMedia('(forced-colors: active)');
}

/**
 * Applies a caller-supplied product theme token and optional brand accent color
 * (preset name or any #hex color) onto a root element, returning a deterministic
 * cleanup function that restores the exact prior dataset and inline CSS variables.
 */
export function applyProductTheme(
  root: ProductThemeRootTarget,
  themeToken?: string | null,
  brandColor?: string | null,
): () => void {
  const previousTheme = root.dataset.productTheme;
  const previousInlineVars = new Map<string, string>();

  if (!themeToken) {
    delete root.dataset.productTheme;
  } else {
    root.dataset.productTheme = themeToken;
  }

  if (root.style && brandColor) {
    const derived = deriveBrandAccentTokens(brandColor, resolveRootColorMode(root));
    if (derived) {
      for (const cssVar of BRAND_ACCENT_CSS_VAR_KEYS) {
        previousInlineVars.set(cssVar, root.style.getPropertyValue(cssVar));
        root.style.setProperty(cssVar, derived[cssVar]);
      }
    }
  }

  return () => {
    if (previousTheme === undefined) {
      delete root.dataset.productTheme;
    } else {
      root.dataset.productTheme = previousTheme;
    }

    if (root.style) {
      for (const [cssVar, prevValue] of previousInlineVars.entries()) {
        if (prevValue) {
          root.style.setProperty(cssVar, prevValue);
        } else {
          root.style.removeProperty(cssVar);
        }
      }
    }
  };
}

/**
 * Generic IoC hook that scopes semantic CSS custom properties on document.documentElement
 * using any caller-supplied product theme token and optional brand accent color
 * (preset name or any #hex color). Automatically re-derives tokens when `.dark` toggles
 * and yields to OS system colors whenever `forced-colors: active` is enabled.
 */
export function useProductTheme(themeToken?: string | null, brandColor?: string | null): void {
  useIsomorphicLayoutEffect(() => {
    if (typeof document === 'undefined') {
      return undefined;
    }
    const root = document.documentElement;
    const forcedColorsQuery = getForcedColorsMediaQuery();
    const resolveEffectiveBrandColor = () => (forcedColorsQuery?.matches ? null : brandColor);

    let cleanup = applyProductTheme(root, themeToken, resolveEffectiveBrandColor());

    if (!brandColor) {
      return cleanup;
    }

    const reapply = () => {
      cleanup();
      cleanup = applyProductTheme(root, themeToken, resolveEffectiveBrandColor());
    };

    let lastIsDark = root.classList.contains('dark');
    const observer =
      typeof MutationObserver !== 'undefined'
        ? new MutationObserver(() => {
            const nextIsDark = root.classList.contains('dark');
            if (nextIsDark !== lastIsDark) {
              lastIsDark = nextIsDark;
              reapply();
            }
          })
        : null;
    observer?.observe(root, { attributes: true, attributeFilter: ['class'] });
    forcedColorsQuery?.addEventListener('change', reapply);

    return () => {
      forcedColorsQuery?.removeEventListener('change', reapply);
      observer?.disconnect();
      cleanup();
    };
  }, [themeToken, brandColor]);
}
