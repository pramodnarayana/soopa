import { AuthType, type AuthTypeValue, ReplayStage, type ReplayStageValue } from './enums';

const AUTH_TYPE_SET: ReadonlySet<string> = new Set(Object.values(AuthType));
export function isAuthTypeValue(candidate: string): candidate is AuthTypeValue {
  return AUTH_TYPE_SET.has(candidate);
}

const REPLAY_STAGE_SET: ReadonlySet<string> = new Set(Object.values(ReplayStage));
export function isReplayStageValue(candidate: string): candidate is ReplayStageValue {
  return REPLAY_STAGE_SET.has(candidate);
}
