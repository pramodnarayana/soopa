export interface DashboardData {
  id?: string;
  name?: string;
  email?: string;
  permissions?: string[];
  status?: string;
  tenant_id?: number;
  rls_enforced_tenant?: string | null;
  [key: string]: unknown;
}

export interface IDashboardRepository {
  getDashboardData(): Promise<DashboardData>;
}
