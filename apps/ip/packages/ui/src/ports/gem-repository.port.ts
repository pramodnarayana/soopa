import type { ApiProblem, Result } from '@soopa/ui';
import type {
  ConfirmGemMatchInput,
  ListGemEntriesFilter,
  ReconcileGemCrosswalkInput,
  ReconcileGemCrosswalkResult,
} from '../domain/gem';
import type { GlobalEntityMapEntry } from '../domain/trace';

export interface GemRepositoryPort {
  listGemEntries(
    tenantId: string,
    filter?: ListGemEntriesFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>>;

  reconcileGemCrosswalk(
    tenantId: string,
    input: ReconcileGemCrosswalkInput,
    signal?: AbortSignal,
  ): Promise<Result<ReconcileGemCrosswalkResult, ApiProblem>>;

  confirmGemMatch(
    tenantId: string,
    gemId: string,
    input: ConfirmGemMatchInput,
    signal?: AbortSignal,
  ): Promise<Result<GlobalEntityMapEntry, ApiProblem>>;
}
