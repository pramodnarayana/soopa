import type { ConnectorPropertySpec } from '../../domain/catalog';
import { normalizeAuthType } from '../../domain/catalog-auth';
import {
  AuthType,
  ConnectorPropertyKey,
  ConnectorPropertyType,
  type JsonRecord,
} from '../../domain/enums';

export interface SplitConnectorFormValues {
  readonly publicConfig: JsonRecord;
  readonly rawCredentials: JsonRecord;
}

const AUTH_PROPERTY_VISIBILITY_RULE: Readonly<Record<string, ReadonlySet<string>>> = {
  [ConnectorPropertyKey.TOKEN]: new Set([AuthType.BEARER_TOKEN, AuthType.API_KEY]),
  [ConnectorPropertyKey.PARAM_NAME]: new Set([AuthType.API_KEY]),
  [ConnectorPropertyKey.PLACEMENT]: new Set([AuthType.API_KEY]),
  [ConnectorPropertyKey.USERNAME]: new Set([
    AuthType.BASIC_AUTH,
    AuthType.SASL_PLAINTEXT,
    AuthType.SASL_SSL,
  ]),
  [ConnectorPropertyKey.PASSWORD]: new Set([
    AuthType.BASIC_AUTH,
    AuthType.SASL_PLAINTEXT,
    AuthType.SASL_SSL,
  ]),
  [ConnectorPropertyKey.TOKEN_URL]: new Set([AuthType.OAUTH2_CLIENT_CREDENTIALS, AuthType.OAUTH2]),
  [ConnectorPropertyKey.CLIENT_ID]: new Set([AuthType.OAUTH2_CLIENT_CREDENTIALS, AuthType.OAUTH2]),
  [ConnectorPropertyKey.CLIENT_SECRET]: new Set([
    AuthType.OAUTH2_CLIENT_CREDENTIALS,
    AuthType.OAUTH2,
  ]),
};

export function isSecretConnectorProperty(prop: ConnectorPropertySpec): boolean {
  return (
    prop.type === ConnectorPropertyType.SECRET_TEXT || prop.type === ConnectorPropertyType.OAUTH
  );
}

export function isPropertyVisible(
  prop: ConnectorPropertySpec,
  values: Readonly<Record<string, unknown>>,
  allProperties?: readonly ConnectorPropertySpec[],
): boolean {
  if (prop.name === ConnectorPropertyKey.SECRET_TOKEN) {
    const rawStrat =
      values[ConnectorPropertyKey.VERIFICATION_STRATEGY] ??
      allProperties?.find((p) => p.name === ConnectorPropertyKey.VERIFICATION_STRATEGY)
        ?.defaultValue;
    if (typeof rawStrat === 'string') {
      const normalizedStrat = rawStrat.trim().toUpperCase();
      if (normalizedStrat === 'PUBLIC_UNAUTHENTICATED' || normalizedStrat === 'NO_AUTH') {
        return false;
      }
    }
  }

  const hasAuthTypeProp =
    allProperties?.some((p) => p.name === ConnectorPropertyKey.AUTH_TYPE) ?? false;
  const rawAuthType =
    values[ConnectorPropertyKey.AUTH_TYPE] ??
    allProperties?.find((p) => p.name === ConnectorPropertyKey.AUTH_TYPE)?.defaultValue;
  const currentAuthType = typeof rawAuthType === 'string' ? normalizeAuthType(rawAuthType) : null;

  // Only apply dynamic auth-based filtering if an auth_type discriminator exists
  if (!hasAuthTypeProp && values[ConnectorPropertyKey.AUTH_TYPE] === undefined) {
    return true;
  }

  if (!currentAuthType) {
    return true;
  }

  const allowedAuthTypes = AUTH_PROPERTY_VISIBILITY_RULE[prop.name];
  if (allowedAuthTypes) {
    return allowedAuthTypes.has(currentAuthType);
  }

  return true;
}

export function resolvePropertyLabel(
  prop: ConnectorPropertySpec,
  currentAuthType?: string | null,
): string {
  if (prop.name === ConnectorPropertyKey.ENDPOINT_SLUG) {
    return 'Webhook URL';
  }
  if (prop.name === ConnectorPropertyKey.TOKEN && currentAuthType) {
    const normalized = normalizeAuthType(currentAuthType);
    if (normalized === AuthType.BEARER_TOKEN) {
      return 'Bearer Token';
    }
    if (normalized === AuthType.API_KEY) {
      return 'API Key Secret';
    }
  }
  return prop.label;
}

export function resolvePropertyDescription(
  prop: ConnectorPropertySpec,
  currentAuthType?: string | null,
): string | null {
  if (prop.name === ConnectorPropertyKey.TOKEN && currentAuthType) {
    const normalized = normalizeAuthType(currentAuthType);
    if (normalized === AuthType.BEARER_TOKEN) {
      return 'Bearer token sent in the Authorization header (Authorization: Bearer <token>).';
    }
    if (normalized === AuthType.API_KEY) {
      return 'API key secret passed via header or query parameter.';
    }
  }
  return prop.description;
}

export function splitSpecFormValues(
  properties: readonly ConnectorPropertySpec[],
  values: Readonly<Record<string, unknown>>,
): SplitConnectorFormValues {
  const publicConfig: Record<string, unknown> = {};
  const rawCredentials: Record<string, unknown> = {};

  for (const prop of properties) {
    if (!isPropertyVisible(prop, values, properties)) {
      continue;
    }
    const rawVal = values[prop.name] !== undefined ? values[prop.name] : prop.defaultValue;
    if (rawVal === undefined || rawVal === null || rawVal === '') {
      continue;
    }
    if (isSecretConnectorProperty(prop)) {
      rawCredentials[prop.name] = rawVal;
    } else {
      publicConfig[prop.name] = rawVal;
    }
  }

  return { publicConfig, rawCredentials };
}
