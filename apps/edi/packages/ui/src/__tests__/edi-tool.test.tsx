import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { UcpNetworkProvider } from '../contexts/UcpNetworkContext';
import { EdiToolPage } from '../routes/tenant/edi_tool';

describe('EdiToolPage', () => {
  it('renders Document option instead of Human Readable for output formats consistent with transactions', () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const html = renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <UcpNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
          <EdiToolPage />
        </UcpNetworkProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('>Document<');
    expect(html).not.toContain('Human Readable');
    expect(html).toContain('>Business JSON<');
    expect(html).toContain('>EDI JSON<');
    expect(html).toContain('>API Payload<');
  });
});
