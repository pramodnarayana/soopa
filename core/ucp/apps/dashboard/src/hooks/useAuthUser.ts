import { useQuery } from '@tanstack/react-query';
import { useAuth } from 'react-oidc-context';
import { useUcpApiClient } from '@/contexts/UcpApiClientContext';

export interface AuthUser {
  authenticated: boolean;
  subject?: string;
  email?: string;
  name?: string;
  tenantId?: string;
  idpRealm?: string;
  isPlatformAdmin?: boolean;
  mfaVerified?: boolean;
  capabilities?: string[];
  authorizedTenants?: string[];
  subscribedApps?: string[];
  errorCode?: string | null;
  errorMessage?: string | null;
}

export const useAuthUser = () => {
  const auth = useAuth();
  const apiClient = useUcpApiClient();
  const token = auth.user?.access_token ?? null;
  // Scope the query key to the active session token's tail signature so a fresh login
  // never inherits a stale `{ authenticated: false }` cache entry from a prior session.
  const sessionKey = token ? `${auth.user?.profile?.sub ?? ''}:${token.slice(-16)}` : 'anonymous';

  return useQuery({
    queryKey: ['auth', 'me', sessionKey],
    queryFn: () => apiClient.get<AuthUser>('/auth/me'),
    enabled: Boolean(token),
    staleTime: 5 * 60 * 1000, // 5 minutes
    retry: false,
  });
};
