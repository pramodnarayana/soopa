import type { ApiProblem, FrontendLoggerPort, HttpClientPort, Result } from '@soopa/ui';
import type { IpDashboardSummary, IpDashboardWindow } from '../../../domain/dashboard';
import type { DashboardRepositoryPort } from '../../../ports/dashboard-repository.port';
import { mapIpDashboardSummaryFromWire } from '../mappers/dashboard.mapper';
import { parseAndMapResult } from '../parse-wire';
import { IpDashboardSummaryWireSchema } from '../schemas/dashboard.schema';

export class HttpDashboardRepository implements DashboardRepositoryPort {
  private readonly httpClient: HttpClientPort;
  private readonly logger?: FrontendLoggerPort;

  constructor(httpClient: HttpClientPort, logger?: FrontendLoggerPort) {
    this.httpClient = httpClient;
    this.logger = logger;
  }

  public async getDashboardSummary(
    tenantId: string,
    window: IpDashboardWindow = '24h',
    signal?: AbortSignal,
  ): Promise<Result<IpDashboardSummary, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/dashboard`,
      {
        params: { window },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      IpDashboardSummaryWireSchema,
      mapIpDashboardSummaryFromWire,
      'GET /ip/dashboard',
      this.logger,
    );
  }
}
