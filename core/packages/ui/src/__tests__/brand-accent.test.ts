// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyProductTheme, useProductTheme } from '../contexts/useProductTheme';
import {
  BRAND_ACCENT_CSS_VAR_KEYS,
  BRAND_ACCENT_PRESETS,
  BrandAccentPreset,
  computeContrastRatio,
  deriveBrandAccentTokens,
  hslToRgb,
  parseBrandColorHex,
  rgbToHsl,
} from '../lib/brand-accent';

afterEach(() => {
  delete document.documentElement.dataset.productTheme;
  document.documentElement.classList.remove('dark');
  for (const key of BRAND_ACCENT_CSS_VAR_KEYS) {
    document.documentElement.style.removeProperty(key);
  }
});

function parseHslCssToRgb(hslCss: string) {
  const match = /^hsl\(\s*(\d+)\s+(\d+)%\s+(\d+)%(?:\s*\/\s*[\d.]+)?\s*\)$/i.exec(hslCss.trim());
  if (!match) {
    throw new Error(`Unexpected HSL string: ${hslCss}`);
  }
  return hslToRgb({
    h: Number(match[1]),
    s: Number(match[2]),
    l: Number(match[3]),
  });
}

describe('brand-accent WCAG derivation engine', () => {
  it('derives obsidian ink primary-foreground and accessible amber brand-ink for Solar Yellow', () => {
    const light = deriveBrandAccentTokens(BrandAccentPreset.SOLAR_YELLOW, 'light');
    expect(light).not.toBeNull();
    expect(light!['--primary-foreground']).toBe('hsl(222 47% 7%)');
    expect(light!['--sidebar-primary-foreground']).toBe('hsl(222 47% 7%)');

    const primaryRgb = parseHslCssToRgb(light!['--primary']);
    const fgRgb = parseHslCssToRgb(light!['--primary-foreground']);
    expect(computeContrastRatio(primaryRgb, fgRgb)).toBeGreaterThanOrEqual(10);

    const brandInkRgb = parseHslCssToRgb(light!['--brand-ink']);
    expect(computeContrastRatio(brandInkRgb, { r: 255, g: 255, b: 255 })).toBeGreaterThanOrEqual(
      5.0,
    );
    // Warm-amber hue shift avoids muddy olive-brown on darkened yellow ink
    const inkHueMatch = /^hsl\((\d+)/.exec(light!['--brand-ink']);
    expect(Number(inkHueMatch?.[1])).toBeLessThan(42);

    const dark = deriveBrandAccentTokens(BrandAccentPreset.SOLAR_YELLOW, 'dark');
    expect(dark).not.toBeNull();
    expect(dark!['--primary-foreground']).toBe('hsl(222 47% 7%)');
    const darkInkRgb = parseHslCssToRgb(dark!['--brand-ink']);
    expect(computeContrastRatio(darkInkRgb, { r: 20, g: 24, b: 31 })).toBeGreaterThanOrEqual(5.0);
  });

  it('derives crisp white primary-foreground for dark presets like Indigo', () => {
    const light = deriveBrandAccentTokens(BrandAccentPreset.INDIGO, 'light');
    expect(light).not.toBeNull();
    expect(light!['--primary-foreground']).toBe('hsl(0 0% 100%)');
  });

  it('guarantees WCAG AA text contrast across every preset and arbitrary custom hex colors', () => {
    const samples = [
      ...Object.values(BRAND_ACCENT_PRESETS),
      '#FF4D00',
      '#00E5FF',
      '#A3E635',
      '#111827',
      '#FFF000',
      '#38bdf8',
      '#f0f',
    ];

    for (const color of samples) {
      const light = deriveBrandAccentTokens(color, 'light');
      const dark = deriveBrandAccentTokens(color, 'dark');
      expect(light).not.toBeNull();
      expect(dark).not.toBeNull();

      const lightPrimaryContrast = computeContrastRatio(
        parseHslCssToRgb(light!['--primary']),
        parseHslCssToRgb(light!['--primary-foreground']),
      );
      expect(lightPrimaryContrast).toBeGreaterThanOrEqual(4.5);

      const lightInkContrast = computeContrastRatio(parseHslCssToRgb(light!['--brand-ink']), {
        r: 255,
        g: 255,
        b: 255,
      });
      expect(lightInkContrast).toBeGreaterThanOrEqual(5.0);

      const darkInkContrast = computeContrastRatio(parseHslCssToRgb(dark!['--brand-ink']), {
        r: 20,
        g: 24,
        b: 31,
      });
      expect(darkInkContrast).toBeGreaterThanOrEqual(5.0);
    }
  });

  it('normalizes edge hues below 360 and clamps ultra-light custom hexes in light mode', () => {
    const nearRedHsl = rgbToHsl({ r: 255, g: 0, b: 1 });
    expect(nearRedHsl.h).toBeGreaterThanOrEqual(0);
    expect(nearRedHsl.h).toBeLessThan(360);

    const whiteDerived = deriveBrandAccentTokens('#FFFFFF', 'light');
    expect(whiteDerived).not.toBeNull();
    const lMatch = /hsl\(\d+\s+\d+%\s+(\d+)%\)/.exec(whiteDerived!['--primary']);
    expect(Number(lMatch?.[1])).toBeLessThanOrEqual(82);
  });

  it('yields to OS system colors in useProductTheme when forced-colors is active', () => {
    const globalWithAct = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    globalWithAct.IS_REACT_ACT_ENVIRONMENT = true;

    let forcedColorsActive = true;
    const listeners = new Set<() => void>();
    const originalMatchMedia = window.matchMedia;
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        get matches() {
          return query.includes('forced-colors') ? forcedColorsActive : false;
        },
        media: query,
        addEventListener: (_event: string, listener: () => void) => listeners.add(listener),
        removeEventListener: (_event: string, listener: () => void) => listeners.delete(listener),
      })),
    });

    function ThemeHost() {
      useProductTheme('workspace-hc', '#10B981');
      return React.createElement('span', null, 'hc');
    }

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    try {
      act(() => {
        root.render(React.createElement(ThemeHost));
      });
      expect(document.documentElement.dataset.productTheme).toBe('workspace-hc');
      expect(document.documentElement.style.getPropertyValue('--primary')).toBe('');

      forcedColorsActive = false;
      act(() => {
        for (const listener of listeners) {
          listener();
        }
      });
      expect(document.documentElement.style.getPropertyValue('--primary')).toContain('hsl(');

      act(() => {
        root.unmount();
      });
      expect(document.documentElement.style.getPropertyValue('--primary')).toBe('');
    } finally {
      container.remove();
      Object.defineProperty(window, 'matchMedia', {
        configurable: true,
        value: originalMatchMedia,
      });
    }
  });

  it('returns null for invalid or empty color strings', () => {
    expect(parseBrandColorHex('')).toBeNull();
    expect(parseBrandColorHex('not-a-color')).toBeNull();
    expect(deriveBrandAccentTokens('rgb(1,2,3)', 'light')).toBeNull();
  });

  it('applies brand CSS variables on documentElement and restores prior values cleanly on cleanup', () => {
    document.documentElement.style.setProperty('--primary', 'hsl(243 75% 59%)');

    const cleanup = applyProductTheme(document.documentElement, 'workspace-a', '#10B981');
    expect(document.documentElement.dataset.productTheme).toBe('workspace-a');
    expect(document.documentElement.style.getPropertyValue('--primary')).not.toBe(
      'hsl(243 75% 59%)',
    );
    expect(document.documentElement.style.getPropertyValue('--brand-ink')).toContain('hsl(');

    cleanup();
    expect(document.documentElement.dataset.productTheme).toBeUndefined();
    expect(document.documentElement.style.getPropertyValue('--primary')).toBe('hsl(243 75% 59%)');
    expect(document.documentElement.style.getPropertyValue('--brand-ink')).toBe('');
  });

  it('live-updates derived CSS variables via useProductTheme when .dark class toggles', async () => {
    const globalWithAct = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    globalWithAct.IS_REACT_ACT_ENVIRONMENT = true;
    function ThemeHost({ color }: { readonly color: string }) {
      useProductTheme('workspace-b', color);
      return React.createElement('span', null, 'themed');
    }

    const container = document.createElement('div');
    document.body.appendChild(container);
    const root = createRoot(container);

    act(() => {
      root.render(React.createElement(ThemeHost, { color: 'solar-yellow' }));
    });
    const lightInk = document.documentElement.style.getPropertyValue('--brand-ink');
    expect(lightInk).toContain('hsl(');

    document.documentElement.classList.add('dark');
    await new Promise((resolve) => setTimeout(resolve, 10));

    const darkInk = document.documentElement.style.getPropertyValue('--brand-ink');
    expect(darkInk).toContain('hsl(');
    expect(darkInk).not.toBe(lightInk);

    act(() => {
      root.unmount();
    });
    container.remove();
    expect(document.documentElement.dataset.productTheme).toBeUndefined();
    expect(document.documentElement.style.getPropertyValue('--brand-ink')).toBe('');
  });
});
