import { type JsonRecord, ReplayStage, type ReplayStageValue } from '../enums';
import type { IpTrace } from '../trace';
import { isOutboundFailed } from '../trace-helpers';

export interface ReplayEligibility {
  readonly stages: readonly ReplayStageValue[];
  readonly modifiableStages: readonly ReplayStageValue[];
  readonly recommendedStage: ReplayStageValue | null;
}

function hasFailedOutbound(trace: IpTrace): boolean {
  return trace.outboundRecords.some(isOutboundFailed);
}

function selectRecommendedStage(
  trace: IpTrace,
  stages: readonly ReplayStageValue[],
): ReplayStageValue | null {
  if (hasFailedOutbound(trace) && stages.includes(ReplayStage.RETRY_DELIVER)) {
    return ReplayStage.RETRY_DELIVER;
  }
  if (trace.normalizationRejections.length > 0 && stages.includes(ReplayStage.RETRY_NORMALIZE)) {
    return ReplayStage.RETRY_NORMALIZE;
  }
  if (trace.replicaRejections.length > 0 && stages.includes(ReplayStage.RETRY_INGEST)) {
    return ReplayStage.RETRY_INGEST;
  }
  return stages.at(-1) ?? null;
}

export function deriveEligibleReplayStages(trace: IpTrace): ReplayEligibility {
  const stages: ReplayStageValue[] = [];
  const modifiableStages: ReplayStageValue[] = [];

  if (trace.inboundRecord !== null) {
    stages.push(ReplayStage.RETRY_INGEST);
    modifiableStages.push(ReplayStage.RETRY_INGEST);
  }
  if (trace.replicaRecords.length > 0) {
    stages.push(ReplayStage.RETRY_NORMALIZE);
  }
  if (trace.canonicalRefs.length > 0) {
    stages.push(ReplayStage.RETRY_STITCH);
    modifiableStages.push(ReplayStage.RETRY_STITCH);
  }
  if (trace.outboundRecords.length > 0) {
    stages.push(ReplayStage.RETRY_DELIVER);
  }

  return {
    stages,
    modifiableStages,
    recommendedStage: selectRecommendedStage(trace, stages),
  };
}

export interface ReplayStagePermissions {
  readonly canReadRaw: boolean;
  readonly canReadCanonical: boolean;
}

export function isReplayStageAuthorized(
  stage: ReplayStageValue,
  perms: ReplayStagePermissions,
): boolean {
  if (
    stage === ReplayStage.RETRY_INGEST ||
    stage === ReplayStage.RETRY_NORMALIZE ||
    stage === ReplayStage.RETRY_DELIVER
  ) {
    return perms.canReadRaw;
  }
  if (stage === ReplayStage.RETRY_STITCH) {
    return perms.canReadCanonical;
  }
  return false;
}

export function filterAuthorizedReplayStages(
  stages: readonly ReplayStageValue[],
  perms: ReplayStagePermissions,
): readonly ReplayStageValue[] {
  return stages.filter((stage) => isReplayStageAuthorized(stage, perms));
}

export function isUnhydratedInboundPayload(trace: IpTrace): boolean {
  const inbound = trace.inboundRecord;
  return inbound !== null && inbound.requestS3Key !== null && inbound.requestBody === null;
}

export function extractModifiablePayloadSeed(
  trace: IpTrace,
  stage: ReplayStageValue,
  seedCanonicalData?: JsonRecord,
): JsonRecord {
  if (stage === ReplayStage.RETRY_INGEST) {
    return trace.inboundRecord?.requestBody ?? {};
  }
  return seedCanonicalData ?? {};
}
