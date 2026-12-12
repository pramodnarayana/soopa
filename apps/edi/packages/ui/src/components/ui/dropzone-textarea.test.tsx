import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CertificateInput } from './certificate-input';
import { DropzoneTextarea } from './dropzone-textarea';

describe('DropzoneTextarea', () => {
  it('renders placeholder, hint, upload control, and extraActions when empty', () => {
    const html = renderToStaticMarkup(
      <DropzoneTextarea
        value=""
        onChange={() => undefined}
        placeholder="Paste X12, EDIFACT, JSON, or XML..."
        emptyHint="Drop file or paste"
        extraActions={<button type="button">Insert Sample 204</button>}
      />,
    );

    expect(html).toContain('Paste X12, EDIFACT, JSON, or XML...');
    expect(html).toContain('Drop file or paste');
    expect(html).toContain('Upload');
    expect(html).toContain('Insert Sample 204');
    expect(html).not.toContain('Clear');
  });

  it('renders valid status and Clear control when value and valid status are set', () => {
    const html = renderToStaticMarkup(
      <DropzoneTextarea
        value="ST*204*0001~"
        onChange={() => undefined}
        placeholder="Paste payload"
        emptyHint="Drop file or paste"
        status={{ valid: true, message: 'X12 · 204 · 12 B' }}
      />,
    );

    expect(html).toContain('X12 · 204 · 12 B');
    expect(html).toContain('Clear');
    expect(html).not.toContain('aria-invalid="true"');
  });

  it('sets aria-invalid when validation status is invalid', () => {
    const html = renderToStaticMarkup(
      <DropzoneTextarea
        value="bad"
        onChange={() => undefined}
        placeholder="Paste payload"
        emptyHint="Drop file or paste"
        status={{ valid: false, message: 'Invalid format' }}
      />,
    );

    expect(html).toContain('Invalid format');
    expect(html).toContain('aria-invalid="true"');
  });

  it('renders Clear control for whitespace-only input without hiding empty status hint', () => {
    const html = renderToStaticMarkup(
      <DropzoneTextarea
        value="   "
        onChange={() => undefined}
        placeholder="Paste payload"
        emptyHint="Drop file or paste"
        status={null}
      />,
    );

    expect(html).toContain('Clear');
    expect(html).toContain('Drop file or paste');
  });
});

describe('CertificateInput', () => {
  it('preserves certificate validation messaging via shared DropzoneTextarea', () => {
    const html = renderToStaticMarkup(
      <CertificateInput value="not-a-pem" onChange={() => undefined} mode="certificate" />,
    );

    expect(html).toContain('Expected -----BEGIN CERTIFICATE----- block');
    expect(html).toContain('Clear');
  });
});
