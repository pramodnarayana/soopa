import { cn } from '@soopa/ui';
import type React from 'react';

export type IpEmptyStateIllustrationVariant = 'connections' | 'stitches' | 'mapper' | 'crosswalk';

export interface IpEmptyStateIllustrationProps {
  readonly variant: IpEmptyStateIllustrationVariant;
  readonly className?: string;
}

/**
 * Lightweight, theme-aware vector empty-state illustrations styled with design tokens.
 */
export function IpEmptyStateIllustration({
  variant,
  className,
}: IpEmptyStateIllustrationProps): React.JSX.Element {
  const baseClass = cn('h-24 w-44 text-muted-foreground select-none', className);

  if (variant === 'connections') {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 180 96"
        fill="none"
        aria-hidden="true"
        data-empty-illustration="connections"
        className={baseClass}
      >
        {/* Subtle dot grid backdrop */}
        <circle cx="90" cy="48" r="38" fill="var(--muted)" fillOpacity="0.45" />
        {/* Left connector tile */}
        <rect
          x="18"
          y="24"
          width="46"
          height="48"
          rx="12"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <rect
          x="28"
          y="34"
          width="14"
          height="14"
          rx="4"
          fill="var(--primary)"
          fillOpacity="0.18"
        />
        <rect x="28" y="54" width="26" height="4" rx="2" fill="var(--border)" />
        <rect x="28" y="61" width="18" height="3.5" rx="1.75" fill="var(--muted)" />
        {/* Right connector tile */}
        <rect
          x="116"
          y="24"
          width="46"
          height="48"
          rx="12"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <rect
          x="126"
          y="34"
          width="14"
          height="14"
          rx="4"
          fill="var(--primary)"
          fillOpacity="0.18"
        />
        <rect x="126" y="54" width="26" height="4" rx="2" fill="var(--border)" />
        <rect x="126" y="61" width="18" height="3.5" rx="1.75" fill="var(--muted)" />
        {/* Dashed bridge & center hub */}
        <line
          x1="64"
          y1="48"
          x2="116"
          y2="48"
          stroke="var(--primary)"
          strokeOpacity="0.55"
          strokeWidth="1.75"
          strokeDasharray="4 4"
        />
        <circle
          cx="90"
          cy="48"
          r="11"
          fill="var(--card)"
          stroke="var(--primary)"
          strokeWidth="1.75"
        />
        <path
          d="M86.5 48h7M90 44.5v7"
          stroke="var(--primary)"
          strokeWidth="1.75"
          strokeLinecap="round"
        />
      </svg>
    );
  }

  if (variant === 'mapper') {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 180 96"
        fill="none"
        aria-hidden="true"
        data-empty-illustration="mapper"
        className={baseClass}
      >
        {/* Source schema card */}
        <rect
          x="12"
          y="16"
          width="52"
          height="64"
          rx="10"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <rect
          x="20"
          y="25"
          width="24"
          height="4.5"
          rx="2.25"
          fill="var(--primary)"
          fillOpacity="0.3"
        />
        <rect x="20" y="37" width="32" height="4" rx="2" fill="var(--border)" />
        <rect x="20" y="49" width="28" height="4" rx="2" fill="var(--border)" />
        <rect x="20" y="61" width="34" height="4" rx="2" fill="var(--border)" />
        {/* Target schema card */}
        <rect
          x="116"
          y="16"
          width="52"
          height="64"
          rx="10"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <rect
          x="124"
          y="25"
          width="24"
          height="4.5"
          rx="2.25"
          fill="var(--primary)"
          fillOpacity="0.3"
        />
        <rect x="124" y="37" width="32" height="4" rx="2" fill="var(--border)" />
        <rect x="124" y="49" width="28" height="4" rx="2" fill="var(--border)" />
        <rect x="124" y="61" width="34" height="4" rx="2" fill="var(--border)" />
        {/* Curved bezier mapping wires */}
        <path
          d="M64 39 C 86 39, 94 39, 116 39"
          stroke="var(--primary)"
          strokeWidth="1.75"
          strokeLinecap="round"
        />
        <path
          d="M64 51 C 88 51, 92 63, 116 63"
          stroke="var(--primary)"
          strokeOpacity="0.65"
          strokeWidth="1.5"
          strokeDasharray="3.5 3.5"
          strokeLinecap="round"
        />
        <path
          d="M64 63 C 88 63, 92 51, 116 51"
          stroke="currentColor"
          strokeOpacity="0.35"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
        <circle cx="64" cy="39" r="3" fill="var(--primary)" />
        <circle cx="116" cy="39" r="3" fill="var(--primary)" />
        <circle
          cx="64"
          cy="51"
          r="2.5"
          fill="var(--card)"
          stroke="var(--primary)"
          strokeWidth="1.5"
        />
        <circle
          cx="116"
          cy="63"
          r="2.5"
          fill="var(--card)"
          stroke="var(--primary)"
          strokeWidth="1.5"
        />
      </svg>
    );
  }

  if (variant === 'crosswalk') {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 180 96"
        fill="none"
        aria-hidden="true"
        data-empty-illustration="crosswalk"
        className={baseClass}
      >
        <circle cx="90" cy="48" r="36" fill="var(--muted)" fillOpacity="0.4" />
        {/* Left identity badge */}
        <rect
          x="14"
          y="33"
          width="46"
          height="30"
          rx="8"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <circle cx="27" cy="48" r="5" fill="var(--primary)" fillOpacity="0.22" />
        <rect x="36" y="44" width="16" height="3.5" rx="1.75" fill="var(--border)" />
        <rect x="36" y="50" width="12" height="3" rx="1.5" fill="var(--muted)" />
        {/* Right identity badge */}
        <rect
          x="120"
          y="33"
          width="46"
          height="30"
          rx="8"
          fill="var(--card)"
          stroke="var(--border)"
          strokeWidth="1.5"
        />
        <circle cx="133" cy="48" r="5" fill="var(--primary)" fillOpacity="0.22" />
        <rect x="142" y="44" width="16" height="3.5" rx="1.75" fill="var(--border)" />
        <rect x="142" y="50" width="12" height="3" rx="1.5" fill="var(--muted)" />
        {/* Crosswalk rails */}
        <line x1="60" y1="48" x2="76" y2="48" stroke="var(--primary)" strokeWidth="1.75" />
        <line x1="104" y1="48" x2="120" y2="48" stroke="var(--primary)" strokeWidth="1.75" />
        {/* Golden Entity Key medallion */}
        <circle
          cx="90"
          cy="48"
          r="14"
          fill="var(--card)"
          stroke="var(--primary)"
          strokeWidth="1.75"
        />
        <circle cx="87.5" cy="48" r="3.2" stroke="var(--primary)" strokeWidth="1.75" />
        <path
          d="M90.7 48h5.3m-2 0v2.5"
          stroke="var(--primary)"
          strokeWidth="1.75"
          strokeLinecap="round"
        />
      </svg>
    );
  }

  // 'stitches'
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 180 96"
      fill="none"
      aria-hidden="true"
      data-empty-illustration="stitches"
      className={baseClass}
    >
      <circle cx="90" cy="48" r="36" fill="var(--muted)" fillOpacity="0.4" />
      <rect
        x="16"
        y="34"
        width="36"
        height="28"
        rx="8"
        fill="var(--card)"
        stroke="var(--border)"
        strokeWidth="1.5"
      />
      <rect x="24" y="44" width="20" height="4" rx="2" fill="var(--primary)" fillOpacity="0.35" />
      <rect x="24" y="51" width="13" height="3" rx="1.5" fill="var(--border)" />
      {/* Center diamond router */}
      <rect
        x="79"
        y="37"
        width="22"
        height="22"
        rx="5"
        transform="rotate(45 90 48)"
        fill="var(--card)"
        stroke="var(--primary)"
        strokeWidth="1.75"
      />
      <circle cx="90" cy="48" r="3.5" fill="var(--primary)" />
      {/* Dual downstream targets */}
      <rect
        x="128"
        y="18"
        width="36"
        height="24"
        rx="7"
        fill="var(--card)"
        stroke="var(--border)"
        strokeWidth="1.5"
      />
      <rect x="136" y="28" width="20" height="4" rx="2" fill="var(--border)" />
      <rect
        x="128"
        y="54"
        width="36"
        height="24"
        rx="7"
        fill="var(--card)"
        stroke="var(--border)"
        strokeWidth="1.5"
      />
      <rect x="136" y="64" width="20" height="4" rx="2" fill="var(--border)" />
      <path d="M52 48h23" stroke="var(--primary)" strokeWidth="1.75" strokeLinecap="round" />
      <path
        d="M105 48 C 115 48, 117 30, 128 30"
        stroke="var(--primary)"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M105 48 C 115 48, 117 66, 128 66"
        stroke="var(--primary)"
        strokeOpacity="0.55"
        strokeWidth="1.5"
        strokeDasharray="3.5 3.5"
        strokeLinecap="round"
      />
    </svg>
  );
}
