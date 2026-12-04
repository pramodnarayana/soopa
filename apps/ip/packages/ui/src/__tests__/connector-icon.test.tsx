// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it } from 'vitest';
import {
  ConnectorIcon,
  deriveConnectorMonogram,
  resolveConnectorAssetUrl,
  sanitizeConnectorIconUrl,
} from '../presentation/shared/ConnectorIcon';
import { IpEmptyStateIllustration } from '../presentation/shared/IpEmptyStateIllustration';

const BUILTIN_CONNECTOR_IDS = [
  'salesforce',
  'hubspot',
  'stripe',
  'servicenow',
  'kafka',
  'redpanda',
  'sftp',
  'http',
  'webhook',
  'universal_simulator',
] as const;

describe('ConnectorIcon', () => {
  it('short-circuits default built-in iconUrl to bundled inline SVG', () => {
    const { container } = render(
      <ConnectorIcon
        appId="salesforce"
        displayName="Salesforce CRM"
        iconUrl="/assets/connectors/salesforce.svg"
        size="md"
      />,
    );

    const wrapper = container.querySelector('[data-connector-icon-tier="bundled"]');
    expect(wrapper).not.toBeNull();
    expect(wrapper?.getAttribute('data-connector-icon-kind')).toBe('brand');
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg')).not.toBeNull();
  });

  it('renders custom override iconUrl image with lazy loading attributes', () => {
    const { container } = render(
      <ConnectorIcon
        appId="acme_custom"
        displayName="Acme Custom ERP"
        iconUrl="/assets/custom/acme_custom.svg"
        size="md"
      />,
    );

    const wrapper = container.querySelector('[data-connector-icon-tier="image"]');
    expect(wrapper).not.toBeNull();

    const img = container.querySelector('img');
    expect(img).not.toBeNull();
    expect(img?.getAttribute('src')).toBe('/assets/custom/acme_custom.svg');
    expect(img?.getAttribute('loading')).toBe('lazy');
    expect(img?.getAttribute('decoding')).toBe('async');
    expect(img?.getAttribute('width')).toBe('28');
    expect(img?.getAttribute('height')).toBe('28');
  });

  it('prefixes custom iconUrl with assetBaseUrl for subpath deployments', () => {
    const { container } = render(
      <ConnectorIcon
        appId="acme_custom"
        displayName="Acme Custom ERP"
        iconUrl="/assets/custom/acme_custom.svg"
        assetBaseUrl="/console/"
        size="md"
      />,
    );

    const img = container.querySelector('img');
    expect(img?.getAttribute('src')).toBe('/console/assets/custom/acme_custom.svg');
  });

  it('falls back to bundled vector mark when custom override iconUrl fails', () => {
    const { container } = render(
      <ConnectorIcon
        appId="stripe"
        displayName="Stripe Payments"
        iconUrl="/assets/custom/stripe_override.svg"
      />,
    );

    const img = container.querySelector('img');
    expect(img).not.toBeNull();
    if (img) {
      fireEvent.error(img);
    }

    expect(container.querySelector('[data-connector-icon-tier="bundled"]')).not.toBeNull();
    expect(container.querySelector('svg')).not.toBeNull();
  });

  it('resets errored image state when custom iconUrl prop updates', () => {
    const { container, rerender } = render(
      <ConnectorIcon appId="hubspot" displayName="HubSpot" iconUrl="/assets/custom/broken.svg" />,
    );

    const brokenImg = container.querySelector('img');
    expect(brokenImg).not.toBeNull();
    if (brokenImg) {
      fireEvent.error(brokenImg);
    }
    expect(container.querySelector('[data-connector-icon-tier="bundled"]')).not.toBeNull();

    rerender(
      <ConnectorIcon
        appId="hubspot"
        displayName="HubSpot"
        iconUrl="/assets/custom/hubspot_v2.svg"
      />,
    );
    const recoveredImg = container.querySelector('img');
    expect(recoveredImg).not.toBeNull();
    expect(recoveredImg?.getAttribute('src')).toBe('/assets/custom/hubspot_v2.svg');
  });

  it('retries custom image when assetBaseUrl updates after error', () => {
    const { container, rerender } = render(
      <ConnectorIcon
        appId="hubspot"
        displayName="HubSpot"
        iconUrl="/assets/custom/hubspot_v2.svg"
      />,
    );

    const initialImg = container.querySelector('img');
    expect(initialImg?.getAttribute('src')).toBe('/assets/custom/hubspot_v2.svg');
    if (initialImg) {
      fireEvent.error(initialImg);
    }
    expect(container.querySelector('[data-connector-icon-tier="bundled"]')).not.toBeNull();

    rerender(
      <ConnectorIcon
        appId="hubspot"
        displayName="HubSpot"
        iconUrl="/assets/custom/hubspot_v2.svg"
        assetBaseUrl="/console"
      />,
    );
    const retriedImg = container.querySelector('img');
    expect(retriedImg).not.toBeNull();
    expect(retriedImg?.getAttribute('src')).toBe('/console/assets/custom/hubspot_v2.svg');
  });

  it('rejects unsafe external or traversal iconUrl values', () => {
    const unsafeUrls = [
      'https://attacker.example/pixel.svg',
      'http://attacker.example/pixel.png',
      '//attacker.example/icon.svg',
      'javascript:alert(1)',
      'data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=',
      '/assets/connectors/../../secret.svg',
      '/assets/connectors/custom.svg?leak=1',
      '/assets/connectors/custom.html',
    ];
    for (const badUrl of unsafeUrls) {
      expect(sanitizeConnectorIconUrl(badUrl)).toBeNull();
    }

    const { container } = render(
      <ConnectorIcon
        appId="acme_custom"
        displayName="Acme Custom"
        iconUrl="https://attacker.example/pixel.svg"
      />,
    );
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('[data-connector-icon-tier="fallback"]')).not.toBeNull();
  });

  it('renders bundled vector marks for every built-in connector id', () => {
    for (const appId of BUILTIN_CONNECTOR_IDS) {
      const { container, unmount } = render(<ConnectorIcon appId={appId} size="sm" />);
      expect(container.querySelector('[data-connector-icon-tier="bundled"]')).not.toBeNull();
      expect(container.querySelector('svg')).not.toBeNull();
      unmount();
    }
  });

  it('renders deterministic two-letter monogram for unknown custom connectors', () => {
    const { container } = render(
      <ConnectorIcon appId="acme_warehouse" displayName="Acme Warehouse" category="STORAGE" />,
    );

    const fallback = container.querySelector('[data-connector-icon-tier="fallback"]');
    expect(fallback).not.toBeNull();
    expect(fallback?.textContent).toBe('AW');
  });

  it('applies accessible image role when label prop is provided', () => {
    render(
      <ConnectorIcon
        appId="kafka"
        displayName="Apache Kafka"
        label="Apache Kafka connector logo"
      />,
    );

    expect(screen.getByRole('img', { name: 'Apache Kafka connector logo' })).toBeTruthy();
  });

  it('derives uppercase monogram from display name', () => {
    expect(deriveConnectorMonogram('Acme Billing Hub', 'acme')).toBe('AB');
    expect(deriveConnectorMonogram('Snowflake', 'snowflake')).toBe('SN');
  });

  it('derives uppercase monogram from appId fallback', () => {
    expect(deriveConnectorMonogram(null, 'custom_erp')).toBe('CE');
    expect(deriveConnectorMonogram('', '')).toBeNull();
  });

  it('ignores unsafe assetBaseUrl prefixes when resolving asset path', () => {
    expect(resolveConnectorAssetUrl('/assets/connectors/a.svg', 'https://evil.tld')).toBe(
      '/assets/connectors/a.svg',
    );
    expect(resolveConnectorAssetUrl('/assets/connectors/a.svg', '//evil.tld')).toBe(
      '/assets/connectors/a.svg',
    );
    expect(resolveConnectorAssetUrl('/assets/connectors/a.svg', '/console/..')).toBe(
      '/assets/connectors/a.svg',
    );
    expect(resolveConnectorAssetUrl('/assets/connectors/a.svg', '/console/')).toBe(
      '/console/assets/connectors/a.svg',
    );
  });
});

describe('IpEmptyStateIllustration', () => {
  it('renders theme-aware SVG illustration for every variant', () => {
    const variants = ['connections', 'mapper', 'crosswalk', 'stitches'] as const;
    for (const variant of variants) {
      const { container, unmount } = render(<IpEmptyStateIllustration variant={variant} />);
      const svg = container.querySelector(`[data-empty-illustration="${variant}"]`);
      expect(svg).not.toBeNull();
      expect(svg?.getAttribute('aria-hidden')).toBe('true');
      unmount();
    }
  });
});
