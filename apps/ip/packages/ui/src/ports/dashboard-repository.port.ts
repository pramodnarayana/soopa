import type { ApiProblem, Result } from '@soopa/ui';
import type { IpDashboardSummary, IpDashboardWindow } from '../domain/dashboard';

export interface DashboardRepositoryPort {
  getDashboardSummary(
    tenantId: string,
    window?: IpDashboardWindow,
    signal?: AbortSignal,
  ): Promise<Result<IpDashboardSummary, ApiProblem>>;
}
