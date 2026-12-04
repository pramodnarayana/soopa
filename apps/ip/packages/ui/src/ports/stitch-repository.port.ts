import type { ApiProblem, Result } from '@soopa/ui';
import type {
  HandlerSpecSummary,
  ListStitchRunsFilter,
  RegisterStitchInput,
  Stitch,
  StitchDefinition,
  StitchRun,
  TriggerStitchEventInput,
  TriggerStitchEventResult,
  UpdateStitchInput,
} from '../domain/stitch';

export interface StitchRepositoryPort {
  listHandlers(
    tenantId: string,
    signal?: AbortSignal,
  ): Promise<Result<readonly HandlerSpecSummary[], ApiProblem>>;

  getHandler(
    tenantId: string,
    handlerId: string,
    signal?: AbortSignal,
  ): Promise<Result<HandlerSpecSummary, ApiProblem>>;

  listDefinitions(
    tenantId: string,
    signal?: AbortSignal,
  ): Promise<Result<readonly StitchDefinition[], ApiProblem>>;

  getDefinition(
    tenantId: string,
    workflowId: string,
    version?: number,
    signal?: AbortSignal,
  ): Promise<Result<StitchDefinition, ApiProblem>>;

  listStitches(
    tenantId: string,
    signal?: AbortSignal,
  ): Promise<Result<readonly Stitch[], ApiProblem>>;

  getStitch(
    tenantId: string,
    stitchId: string,
    signal?: AbortSignal,
  ): Promise<Result<Stitch, ApiProblem>>;

  registerStitch(tenantId: string, input: RegisterStitchInput): Promise<Result<Stitch, ApiProblem>>;

  updateStitch(
    tenantId: string,
    stitchId: string,
    input: UpdateStitchInput,
  ): Promise<Result<Stitch, ApiProblem>>;

  toggleStitchState(
    tenantId: string,
    stitchId: string,
    isActive: boolean,
  ): Promise<Result<Stitch, ApiProblem>>;

  deleteStitch(tenantId: string, stitchId: string): Promise<Result<void, ApiProblem>>;

  dispatchEvent(
    tenantId: string,
    input: TriggerStitchEventInput,
  ): Promise<Result<TriggerStitchEventResult, ApiProblem>>;

  listRuns(
    tenantId: string,
    filter?: ListStitchRunsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly StitchRun[], ApiProblem>>;

  getRun(
    tenantId: string,
    runId: string,
    signal?: AbortSignal,
  ): Promise<Result<StitchRun, ApiProblem>>;
}
