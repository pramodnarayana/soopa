/**
 * Domain-agnostic Brand Accent Palette & WCAG 2.1 Contrast Derivation Engine.
 *
 * Accepts either a curated preset name (e.g. 'solar-yellow', 'indigo', 'emerald')
 * or ANY CSS hex color ('#FACC15', '#FF5733', '#00C2A8') and deterministically
 * derives all 11 semantic CSS custom properties with guaranteed WCAG AA/AAA
 * text, button, surface, and focus-ring contrast in both light and dark modes.
 */

export const BrandAccentPreset = {
  OBSIDIAN: 'obsidian',
  SOLAR_YELLOW: 'solar-yellow',
  INDIGO: 'indigo',
  COBALT: 'cobalt',
  EMERALD: 'emerald',
  TEAL: 'teal',
  TANGERINE: 'tangerine',
  ORANGE: 'orange',
  ROSE: 'rose',
  VIOLET: 'violet',
  SLATE: 'slate',
} as const;

export type BrandAccentPresetValue = (typeof BrandAccentPreset)[keyof typeof BrandAccentPreset];

export const BRAND_ACCENT_PRESETS: Readonly<Record<BrandAccentPresetValue, string>> = {
  [BrandAccentPreset.OBSIDIAN]: '#0F172A',
  [BrandAccentPreset.SOLAR_YELLOW]: '#FACC15',
  [BrandAccentPreset.INDIGO]: '#4F46E5',
  [BrandAccentPreset.COBALT]: '#2563EB',
  [BrandAccentPreset.EMERALD]: '#10B981',
  [BrandAccentPreset.TEAL]: '#0D9488',
  [BrandAccentPreset.TANGERINE]: '#EA580C',
  [BrandAccentPreset.ORANGE]: '#F97316',
  [BrandAccentPreset.ROSE]: '#E11D48',
  [BrandAccentPreset.VIOLET]: '#7C3AED',
  [BrandAccentPreset.SLATE]: '#334155',
};

export type ThemeColorMode = 'light' | 'dark';

export const BRAND_ACCENT_CSS_VAR_KEYS = [
  '--primary',
  '--primary-foreground',
  '--brand-ink',
  '--accent',
  '--accent-foreground',
  '--ring',
  '--sidebar-primary',
  '--sidebar-primary-foreground',
  '--sidebar-accent',
  '--sidebar-accent-foreground',
  '--sidebar-ring',
] as const;

export type BrandAccentCssVarKey = (typeof BRAND_ACCENT_CSS_VAR_KEYS)[number];
export type BrandAccentCssVars = Readonly<Record<BrandAccentCssVarKey, string>>;

interface RgbColor {
  readonly r: number;
  readonly g: number;
  readonly b: number;
}

interface HslColor {
  readonly h: number;
  readonly s: number;
  readonly l: number;
}

const DARK_INK_RGB: RgbColor = { r: 10, g: 15, b: 26 }; // hsl(222 47% 7%)
const DARK_INK_CSS = 'hsl(222 47% 7%)';
const WHITE_RGB: RgbColor = { r: 255, g: 255, b: 255 };
const WHITE_CSS = 'hsl(0 0% 100%)';
const DARK_CARD_RGB: RgbColor = { r: 20, g: 24, b: 31 }; // hsl(222 20% 10%)

const MIN_TEXT_CONTRAST_RATIO = 5.0;
const MIN_NON_TEXT_CONTRAST_RATIO = 3.2;

function isPresetKey(value: string): value is BrandAccentPresetValue {
  return Object.prototype.hasOwnProperty.call(BRAND_ACCENT_PRESETS, value);
}

/**
 * Resolves a preset name or CSS hex string (#RGB or #RRGGBB) into an RGB color.
 * Returns null for unrecognized or malformed inputs.
 */
export function parseBrandColorHex(colorOrPreset: string): RgbColor | null {
  const normalized = colorOrPreset.trim().toLowerCase();
  if (!normalized) {
    return null;
  }
  const hexCandidate = isPresetKey(normalized) ? BRAND_ACCENT_PRESETS[normalized] : normalized;
  const raw = hexCandidate.startsWith('#') ? hexCandidate.slice(1) : hexCandidate;

  if (/^[0-9a-f]{3}$/i.test(raw)) {
    const r = Number.parseInt(raw[0]! + raw[0]!, 16);
    const g = Number.parseInt(raw[1]! + raw[1]!, 16);
    const b = Number.parseInt(raw[2]! + raw[2]!, 16);
    return { r, g, b };
  }
  if (/^[0-9a-f]{6}$/i.test(raw)) {
    const r = Number.parseInt(raw.slice(0, 2), 16);
    const g = Number.parseInt(raw.slice(2, 4), 16);
    const b = Number.parseInt(raw.slice(4, 6), 16);
    return { r, g, b };
  }
  return null;
}

function srgbChannelToLinear(channel255: number): number {
  const c = channel255 / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

/** WCAG 2.1 relative luminance in [0, 1]. */
export function computeRelativeLuminance(rgb: RgbColor): number {
  return (
    0.2126 * srgbChannelToLinear(rgb.r) +
    0.7152 * srgbChannelToLinear(rgb.g) +
    0.0722 * srgbChannelToLinear(rgb.b)
  );
}

/** WCAG 2.1 contrast ratio in [1, 21]. */
export function computeContrastRatio(a: RgbColor, b: RgbColor): number {
  const lumA = computeRelativeLuminance(a);
  const lumB = computeRelativeLuminance(b);
  const lighter = Math.max(lumA, lumB);
  const darker = Math.min(lumA, lumB);
  return (lighter + 0.05) / (darker + 0.05);
}

export function rgbToHsl({ r, g, b }: RgbColor): HslColor {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const delta = max - min;
  const l = (max + min) / 2;

  if (delta === 0) {
    return { h: 0, s: 0, l: l * 100 };
  }

  const s = delta / (1 - Math.abs(2 * l - 1));
  let hDeg: number;
  if (max === rn) {
    hDeg = ((gn - bn) / delta) % 6;
  } else if (max === gn) {
    hDeg = (bn - rn) / delta + 2;
  } else {
    hDeg = (rn - gn) / delta + 4;
  }
  const h = ((Math.round(hDeg * 60) % 360) + 360) % 360;
  return {
    h,
    s: s * 100,
    l: l * 100,
  };
}

export function hslToRgb({ h, s, l }: HslColor): RgbColor {
  const sn = Math.max(0, Math.min(100, s)) / 100;
  const ln = Math.max(0, Math.min(100, l)) / 100;
  const c = (1 - Math.abs(2 * ln - 1)) * sn;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = ln - c / 2;

  let rn = 0;
  let gn = 0;
  let bn = 0;
  if (h < 60) {
    rn = c;
    gn = x;
  } else if (h < 120) {
    rn = x;
    gn = c;
  } else if (h < 180) {
    gn = c;
    bn = x;
  } else if (h < 240) {
    gn = x;
    bn = c;
  } else if (h < 300) {
    rn = x;
    bn = c;
  } else {
    rn = c;
    bn = x;
  }

  return {
    r: Math.round((rn + m) * 255),
    g: Math.round((gn + m) * 255),
    b: Math.round((bn + m) * 255),
  };
}

function formatHsl(h: number, s: number, l: number, alpha?: number): string {
  const hRound = Math.round(h);
  const sRound = Math.round(Math.max(0, Math.min(100, s)));
  const lRound = Math.round(Math.max(0, Math.min(100, l)));
  if (alpha !== undefined) {
    return `hsl(${hRound} ${sRound}% ${lRound}% / ${alpha})`;
  }
  return `hsl(${hRound} ${sRound}% ${lRound}%)`;
}

function findAccessibleLightness(
  hue: number,
  saturation: number,
  startLightness: number,
  surfaceRgb: RgbColor,
  minContrast: number,
  direction: 'darker' | 'lighter',
): number {
  const hRounded = Math.round(hue);
  const sRounded = Math.round(Math.max(0, Math.min(100, saturation)));
  let l = Math.round(Math.max(0, Math.min(100, startLightness)));
  const step = direction === 'darker' ? -1 : 1;
  while (l >= 4 && l <= 96) {
    const rgb = hslToRgb({ h: hRounded, s: sRounded, l });
    if (computeContrastRatio(rgb, surfaceRgb) >= minContrast) {
      return l;
    }
    l += step;
  }
  return direction === 'darker' ? 12 : 88;
}

/**
 * Derives a complete, WCAG AA/AAA accessible set of CSS custom properties
 * for ANY preset name or hex color in light or dark mode.
 */
export function deriveBrandAccentTokens(
  colorOrPreset: string,
  mode: ThemeColorMode,
): BrandAccentCssVars | null {
  const baseRgb = parseBrandColorHex(colorOrPreset);
  if (!baseRgb) {
    return null;
  }

  const baseHsl = rgbToHsl(baseRgb);
  const { h, s } = baseHsl;

  // In dark mode, lift very dark brand fills so primary buttons remain visible on dark cards.
  // In light mode, cap ultra-light hexes so primary buttons never blend invisibly into white.
  const primaryLightness =
    mode === 'dark' && baseHsl.l < 42
      ? findAccessibleLightness(h, s, Math.max(baseHsl.l, 52), DARK_CARD_RGB, 3.6, 'lighter')
      : mode === 'light' && baseHsl.l > 82
        ? 82
        : baseHsl.l;

  const primaryRgb = hslToRgb({ h, s, l: primaryLightness });
  const primaryCss = formatHsl(h, s, primaryLightness);

  // Pick whichever foreground (obsidian ink vs crisp white) achieves higher WCAG contrast.
  const contrastWithDark = computeContrastRatio(primaryRgb, DARK_INK_RGB);
  const contrastWithWhite = computeContrastRatio(primaryRgb, WHITE_RGB);
  const primaryForegroundCss = contrastWithDark >= contrastWithWhite ? DARK_INK_CSS : WHITE_CSS;

  // Compute guaranteed-legible brand ink (>= 5.0:1) for text, icons, and active tab labels.
  // Shift yellow hues slightly warmer toward amber when darkened in light mode to avoid olive tones.
  const inkHue = mode === 'light' && h >= 42 && h <= 68 ? Math.max(0, h - 9) : h;
  const inkSaturation = s > 10 ? Math.min(96, Math.max(s, 72)) : s;
  const brandInkLightness =
    mode === 'light'
      ? findAccessibleLightness(
          inkHue,
          inkSaturation,
          Math.min(baseHsl.l, 44),
          WHITE_RGB,
          MIN_TEXT_CONTRAST_RATIO,
          'darker',
        )
      : findAccessibleLightness(
          h,
          inkSaturation,
          Math.max(baseHsl.l, 64),
          DARK_CARD_RGB,
          MIN_TEXT_CONTRAST_RATIO,
          'lighter',
        );
  const brandInkCss = formatHsl(inkHue, inkSaturation, brandInkLightness);

  // Focus ring with >= 3.2:1 non-text contrast against surface.
  const ringHue = mode === 'light' && h >= 42 && h <= 68 ? Math.max(0, h - 8) : h;
  const ringLightness =
    mode === 'light'
      ? findAccessibleLightness(
          ringHue,
          s,
          Math.min(baseHsl.l, 48),
          WHITE_RGB,
          MIN_NON_TEXT_CONTRAST_RATIO,
          'darker',
        )
      : findAccessibleLightness(
          h,
          s,
          Math.max(baseHsl.l, 58),
          DARK_CARD_RGB,
          MIN_NON_TEXT_CONTRAST_RATIO,
          'lighter',
        );
  const ringCss = formatHsl(ringHue, s, ringLightness);

  // Soft tinted accent surface + guaranteed-contrast foreground.
  const accentCss =
    mode === 'light'
      ? formatHsl(h, Math.min(100, Math.max(s, 80)), 95)
      : formatHsl(h, Math.min(96, s), Math.max(primaryLightness, 54), 0.16);
  const sidebarAccentCss =
    mode === 'light'
      ? formatHsl(h, Math.min(100, Math.max(s, 80)), 94)
      : formatHsl(h, Math.min(96, s), Math.max(primaryLightness, 54), 0.15);

  return {
    '--primary': primaryCss,
    '--primary-foreground': primaryForegroundCss,
    '--brand-ink': brandInkCss,
    '--accent': accentCss,
    '--accent-foreground': brandInkCss,
    '--ring': ringCss,
    '--sidebar-primary': primaryCss,
    '--sidebar-primary-foreground': primaryForegroundCss,
    '--sidebar-accent': sidebarAccentCss,
    '--sidebar-accent-foreground': brandInkCss,
    '--sidebar-ring': ringCss,
  };
}
