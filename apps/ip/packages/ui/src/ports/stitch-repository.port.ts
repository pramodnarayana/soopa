import type { ApiProblem, Result } from '@soopa/ui';
import type {
  BlueprintSummary,
  ListBlueprintsFilter,
  ListStitchesFilter,
  ListStitchRunsFilter,
  ListTenantHubEntitiesFilter,
  RegisterStitchInput,
  Stitch,
  StitchRun,
  TenantHubEntity,
  TriggerStitchEventInput,
  TriggerStitchEventResult,
  UpdateStitchInput,
} from '../domain/stitch';

export interface StitchRepositoryPort {
  listBlueprints(
    tenantId: string,
    filter?: ListBlueprintsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly BlueprintSummary[], ApiProblem>>;

  getBlueprint(
    tenantId: string,
    blueprintId: string,
    signal?: AbortSignal,
  ): Promise<Result<BlueprintSummary, ApiProblem>>;

  listTenantHubEntities(
    tenantId: string,
    filter?: ListTenantHubEntitiesFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly TenantHubEntity[], ApiProblem>>;

  listStitches(
    tenantId: string,
    filter?: ListStitchesFilter,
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
