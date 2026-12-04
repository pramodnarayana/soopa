import type React from 'react';

export const CONNECTOR_ICON_BASE_PATH = '/assets/connectors' as const;

export interface ConnectorBrandMark {
  readonly kind: 'brand' | 'protocol';
  readonly surfaceClass: string;
  readonly render: (className?: string) => React.JSX.Element;
}

const BRAND_SURFACE_CLASS = 'bg-white dark:bg-zinc-50 ring-1 ring-border/80 shadow-2xs' as const;

export const CONNECTOR_BRAND_MARKS: Readonly<Record<string, ConnectorBrandMark>> = {
  salesforce: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M16.95 11.15c1.18-1.22 2.83-1.98 4.66-1.98 2.43 0 4.55 1.33 5.68 3.31.98-.44 2.06-.68 3.21-.68 4.35 0 7.88 3.55 7.88 7.93 0 4.38-3.53 7.93-7.88 7.93-.53 0-1.05-.05-1.56-.16-.99 1.76-2.88 2.95-5.05 2.95-.91 0-1.77-.21-2.53-.58-1.01 2.38-3.36 4.05-6.1 4.05-2.86 0-5.3-1.82-6.23-4.37-.41.09-.83.13-1.27.13-3.4 0-6.16-2.79-6.16-6.24 0-2.31 1.24-4.33 3.09-5.41-.38-.88-.59-1.85-.59-2.87 0-3.99 3.22-7.23 7.2-7.23 2.33 0 4.41 1.11 5.65 3.24Z"
          fill="#00A1E0"
        />
      </svg>
    ),
  },
  hubspot: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M27.35 14.9V11.3a2.75 2.75 0 1 0-2.5 0v3.6a7.17 7.17 0 0 0-3.52 1.48l-8.18-6.37a2.95 2.95 0 1 0-1.66 2.1l8.03 6.26a7.13 7.13 0 0 0 .1 7.24l-2.58 2.58a2.35 2.35 0 1 0 1.78 1.78l2.57-2.57a7.18 7.18 0 1 0 5.96-12.5Zm-1.25 11.2a4.02 4.02 0 1 1 0-8.04 4.02 4.02 0 0 1 0 8.04Z"
          fill="#FF7A59"
        />
      </svg>
    ),
  },
  stripe: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <rect x="4" y="4" width="32" height="32" rx="8" fill="#635BFF" />
        <path
          d="M19.22 15.96c0-1.08.89-1.5 2.36-1.5 2.11 0 4.78.64 6.89 1.78v-6.5c-2.31-.92-4.6-1.28-6.89-1.28-5.64 0-9.39 2.94-9.39 7.86 0 7.67 10.56 6.44 10.56 9.75 0 1.28-1.11 1.7-2.67 1.7-2.31 0-5.26-.95-7.61-2.23v6.58c2.58 1.11 5.2 1.58 7.61 1.58 5.78 0 9.75-2.86 9.75-7.83-.03-8.28-10.61-6.81-10.61-9.91Z"
          fill="#FFFFFF"
        />
      </svg>
    ),
  },
  servicenow: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M20 5.5C11.99 5.5 5.5 11.99 5.5 20c0 4.77 2.3 9 5.85 11.65a2.1 2.1 0 0 0 2.57-.04 10.4 10.4 0 0 1 12.16 0 2.1 2.1 0 0 0 2.57.04A14.47 14.47 0 0 0 34.5 20c0-8.01-6.49-14.5-14.5-14.5Zm0 20.6a6.1 6.1 0 1 1 0-12.2 6.1 6.1 0 0 1 0 12.2Z"
          fill="#293E40"
        />
        <circle cx="20" cy="20" r="3.4" fill="#81B5A1" />
      </svg>
    ),
  },
  kafka: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <g stroke="#18181B" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
          <line x1="15" y1="11.5" x2="15" y2="28.5" />
          <line x1="18.2" y1="18.2" x2="24.5" y2="14.2" />
          <line x1="18.2" y1="21.8" x2="24.5" y2="25.8" />
          <circle cx="15" cy="8.5" r="3.2" fill="#FFFFFF" />
          <circle cx="15" cy="20" r="3.8" fill="#FFFFFF" />
          <circle cx="15" cy="31.5" r="3.2" fill="#FFFFFF" />
          <circle cx="27.2" cy="12.5" r="3.2" fill="#FFFFFF" />
          <circle cx="27.2" cy="27.5" r="3.2" fill="#FFFFFF" />
        </g>
      </svg>
    ),
  },
  redpanda: {
    kind: 'brand',
    surfaceClass: BRAND_SURFACE_CLASS,
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M8.5 13.5c0-3.2 2.4-5.5 5.4-5.5 1.8 0 3.3.8 4.2 2.1.6-.1 1.2-.2 1.9-.2s1.3.1 1.9.2c.9-1.3 2.4-2.1 4.2-2.1 3 0 5.4 2.3 5.4 5.5 0 1.4-.5 2.7-1.3 3.7.5 1.3.8 2.8.8 4.3 0 6.2-4.9 11-11 11S9 27.7 9 21.5c0-1.5.3-3 .8-4.3-.8-1-1.3-2.3-1.3-3.7Z"
          fill="#E2401B"
        />
        <path
          d="M12.6 22.8c0-2.5 2-4.3 4.5-4.3 1.2 0 2.2.4 2.9 1.2.7-.8 1.7-1.2 2.9-1.2 2.5 0 4.5 1.8 4.5 4.3 0 3.5-3.3 6.2-7.4 6.2s-7.4-2.7-7.4-6.2Z"
          fill="#FFFFFF"
        />
        <circle cx="16.2" cy="22.1" r="1.7" fill="#18181B" />
        <circle cx="23.8" cy="22.1" r="1.7" fill="#18181B" />
        <path d="M18.4 25.1h3.2L20 26.8l-1.6-1.7Z" fill="#E2401B" />
      </svg>
    ),
  },
  sftp: {
    kind: 'protocol',
    surfaceClass:
      'bg-amber-50 dark:bg-amber-950/60 ring-1 ring-amber-200/80 dark:ring-amber-500/30 shadow-2xs',
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M6.5 11.4a2.8 2.8 0 0 1 2.8-2.8h6.8l2.7 3h11.9a2.8 2.8 0 0 1 2.8 2.8v14.2a2.8 2.8 0 0 1-2.8 2.8H9.3a2.8 2.8 0 0 1-2.8-2.8V11.4Z"
          fill="#F59E0B"
        />
        <rect x="13.5" y="19.5" width="13" height="9.2" rx="2.4" fill="#92400E" />
        <path
          d="M16.5 19.5v-2.2a3.5 3.5 0 0 1 7 0v2.2"
          stroke="#92400E"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
        <circle cx="20" cy="24.1" r="1.45" fill="#FFFBEB" />
      </svg>
    ),
  },
  http: {
    kind: 'protocol',
    surfaceClass:
      'bg-blue-50 dark:bg-blue-950/60 ring-1 ring-blue-200/80 dark:ring-blue-500/30 shadow-2xs',
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <circle cx="20" cy="20" r="13.2" stroke="#3B82F6" strokeWidth="2.5" />
        <ellipse cx="20" cy="20" rx="6.1" ry="13.2" stroke="#3B82F6" strokeWidth="2.2" />
        <line x1="7.4" y1="15.5" x2="32.6" y2="15.5" stroke="#3B82F6" strokeWidth="2.2" />
        <line x1="7.4" y1="24.5" x2="32.6" y2="24.5" stroke="#3B82F6" strokeWidth="2.2" />
      </svg>
    ),
  },
  webhook: {
    kind: 'protocol',
    surfaceClass:
      'bg-violet-50 dark:bg-violet-950/60 ring-1 ring-violet-200/80 dark:ring-violet-500/30 shadow-2xs',
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M20 9.6a4.2 4.2 0 1 1 3.64 6.3l-4.96 8.6a4.2 4.2 0 1 1-5.74 1.54"
          stroke="#8B5CF6"
          strokeWidth="2.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M13.8 28.2h10.35a4.2 4.2 0 1 1 3.64-2.1"
          stroke="#8B5CF6"
          strokeWidth="2.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="20" cy="11.3" r="2.6" fill="#8B5CF6" />
        <circle cx="11.7" cy="26.5" r="2.6" fill="#8B5CF6" />
        <circle cx="28.3" cy="26.5" r="2.6" fill="#8B5CF6" />
      </svg>
    ),
  },
  universal_simulator: {
    kind: 'protocol',
    surfaceClass:
      'bg-teal-50 dark:bg-teal-950/60 ring-1 ring-teal-200/80 dark:ring-teal-500/30 shadow-2xs',
    render: (className) => (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        className={className}
      >
        <path
          d="M20 6.5 31.8 13.3v13.4L20 33.5 8.2 26.7V13.3L20 6.5Z"
          stroke="#14B8A6"
          strokeWidth="2.5"
          strokeLinejoin="round"
          fill="#14B8A6"
          fillOpacity="0.14"
        />
        <path d="M21.3 12.6 15.5 20.8h4.9l-1.7 6.6 5.8-8.2h-4.9l1.7-6.6Z" fill="#0D9488" />
      </svg>
    ),
  },
};

export function buildBuiltinConnectorIconPath(appId: string): string {
  return `${CONNECTOR_ICON_BASE_PATH}/${appId.trim().toLowerCase()}.svg`;
}

export function resolveConnectorBrandMark(appId?: string | null): ConnectorBrandMark | null {
  if (!appId) {
    return null;
  }
  const key = appId.trim().toLowerCase();
  return CONNECTOR_BRAND_MARKS[key] ?? null;
}
