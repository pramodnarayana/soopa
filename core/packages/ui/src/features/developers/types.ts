export interface ApiToken {
  id: string;
  name: string;
  client_id: string;
  scopes: string[];
  active: boolean;
  last_used_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
}

export interface ApiTokenScopeOption {
  readonly code: string;
  readonly domain: string;
  readonly resource: string;
  readonly action: string;
  readonly display_name: string;
  readonly description: string;
  readonly is_sensitive: boolean;
}

export interface CreateApiTokenPayload {
  name: string;
  scopes?: string[];
  expires_at?: string;
}

export interface UpdateApiTokenPayload {
  readonly name?: string;
  readonly active?: boolean;
  readonly scopes?: string[];
}
