export const IpCapability = {
  RECORDS_CANONICAL_READ: 'ip:records:canonical:read',
  RECORDS_RAW_READ: 'ip:records:raw:read',
  TRACES_READ: 'ip:traces:read',
  SYNC_TRIGGER: 'ip:sync:trigger',
  FLOWS_READ: 'ip:flows:read',
  FLOWS_WRITE: 'ip:flows:write',
  TENANT_ADMIN: 'tenant:admin',
} as const;

export type IpCapabilityValue = (typeof IpCapability)[keyof typeof IpCapability];

const PLATFORM_ADMIN_CAPABILITY = 'platform:admin';

export function hasIpCapability(
  capabilities: ReadonlySet<string>,
  isPlatformAdmin: boolean,
  capability: IpCapabilityValue | string,
): boolean {
  if (isPlatformAdmin) {
    return true;
  }
  if (capabilities.has(IpCapability.TENANT_ADMIN) && capability !== PLATFORM_ADMIN_CAPABILITY) {
    return true;
  }
  return capabilities.has(capability);
}
