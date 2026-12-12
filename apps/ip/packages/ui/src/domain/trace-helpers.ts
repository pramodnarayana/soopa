import { TraceStatus } from './enums';
import type { IpTrace, OutboundRecord } from './trace';

const NON_TERMINAL_OUTBOUND_STATUSES: ReadonlySet<string> = new Set([
  TraceStatus.PENDING,
  TraceStatus.RETRY_SCHEDULED,
  'IN_FLIGHT',
  'RATE_LIMITED',
]);

export function isOutboundFailed(rec: OutboundRecord): boolean {
  if (NON_TERMINAL_OUTBOUND_STATUSES.has(rec.status)) {
    return false;
  }
  return (
    rec.status === TraceStatus.FAILED ||
    rec.status === TraceStatus.REJECTED ||
    rec.status === TraceStatus.DEAD_LETTERED ||
    (rec.responseStatusCode !== null && rec.responseStatusCode >= 400)
  );
}

export function isOutboundDelivered(rec: OutboundRecord): boolean {
  if (isOutboundFailed(rec)) {
    return false;
  }
  return (
    rec.status === TraceStatus.DELIVERED ||
    rec.status === TraceStatus.PROCESSED ||
    (rec.responseStatusCode !== null &&
      rec.responseStatusCode >= 200 &&
      rec.responseStatusCode < 300)
  );
}

export function hasUnhydratedInboundS3(trace: IpTrace | null | undefined): boolean {
  const inbound = trace?.inboundRecord;
  if (!inbound) {
    return false;
  }
  return Boolean(
    (inbound.requestS3Key && inbound.requestBody === null) ||
      (inbound.responseS3Key && inbound.responseBody === null),
  );
}

export function hasUnhydratedOutboundS3(records: readonly OutboundRecord[]): boolean {
  return records.some(
    (rec) =>
      Boolean(rec.requestS3Key && rec.requestBody === null) ||
      Boolean(rec.responseS3Key && rec.responseBody === null),
  );
}

export function hasUnhydratedS3Payloads(trace: IpTrace | null | undefined): boolean {
  if (!trace) {
    return false;
  }
  return hasUnhydratedInboundS3(trace) || hasUnhydratedOutboundS3(trace.outboundRecords);
}
