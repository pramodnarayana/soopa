# `@soopa/ip-ui` Gold Standard Architecture & Modernization Specification

> **Status**: Principal-Architect Approved Clean V1 Specification (Zero Backward-Compatibility Compromise)
> **Branch**: `feat/ip-ui-gold-standard` (branched from `origin/development`)
> **Scope**: `core/packages/ui` (`@soopa/ui`), `apps/edi/packages/ui` (shared HTTP 401 parity), `apps/ip/packages/ip` (`GET /api/v1/tenants/{tenant_id}/ip/dashboard` + Data Plane indexes), `core/ucp/apps/dashboard` (`TenantSidebar`, `/tenant/ip/*` routes, PDP & 401 wiring), and `apps/ip/packages/ui` (`@soopa/ip-ui`)
> **Parity Benchmarks**: `@soopa/ui`, `core/ucp/apps/dashboard`, and `@soopa/edi-ui` (`EdiDashboardPage` + EDI Backend `/dashboard` + 4-Layer Local PDP)

---

## 1. Executive Summary & Clean V1 Architectural Laws

Under Active Development Policy, backward compatibility is **strictly out of scope**. We will not retain wrapper shims, legacy export aliases, synthetic role switchers, or duplicate infrastructure across packages:

1. **Zero Duplicate Platform Network & Result Infrastructure (`@soopa/ui` Single Source of Truth)**:
   - Centralize `readonly onUnauthorized?: () => void` directly on `FetchHttpClientConfig` (`core/packages/ui/src/network/fetch-http-client.ts`) and invoke it on HTTP `401`, eliminating manual per-call 401 wrappers in `apps/edi/packages/ui/src/contexts/createNetworkContext.tsx` and enabling one-line 401 session recovery in `IpUIProvider`.
   - Delete duplicate `@soopa/ip-ui` files `application/result-query-state.ts` (`projectResultQuery` omits `isError`) and `application/mutation-telemetry.ts` (`logResultOutcome`); adopt `projectPlatformResultQuery` and `recordPlatformMutationOutcome` directly from `@soopa/ui` (`core/packages/ui/src/network/result-query.ts`).
2. **Real 4-Layer Local PDP Authorization (Delete Synthetic `IpUserRole`)**:
   - Delete `domain/role.ts` (`IpUserRoleEnum`, `'customer' | 'support'`) and remove `userRole` / `defaultUserRole` from `IpUIProvider` and `IpRepositoriesContext`.
   - Pass real Local PDP `capabilities: readonly string[]` and `isPlatformAdmin: boolean` from `useCapabilities()` (`core/ucp/apps/dashboard/src/routes/_authenticated/tenant/ip.tsx`) into `IpUIProvider`, gating L1/L2 wire diagnostics (`ip:records:raw:read`), replay (`ip:sync:trigger`), writes (`ip:flows:write`), and execution (`ip:flows:execute`) cleanly.
3. **Zero Legacy Wrappers, Redirects, or Dead Files**:
   - Delete `presentation/shared/IpPageHeader.tsx` and use `@soopa/ui` `PageHeader` (`backButton`, `title`, `description`, `actions`) everywhere.
   - Rename `IpCommandCenterPage` cleanly to `IpOverviewPage` (`presentation/overview/IpOverviewPage.tsx`) — zero export aliases, and replace `/tenant/ip` → `/stitches` redirect with `<IpOverviewPage />`.
   - Delete all **9 deprecated/shim files (2,678 LOC)** + dead test files (`StitchDetailDataExplorer.tsx`, `presentation/records/SyncedDataInspectionPanel.tsx`, `RecordInspectorDrawer.tsx`, `StitchDagCanvas.tsx`, and the 5 1-LOC shims), all legacy export aliases (`BusinessDataExplorer`, `RecordDetailInlineExpansion`, `BusinessEntityDataTable`), and duplicate `IpNavigationPort` methods (`toRouteStitchMapper`, `toRouteStitchWorkbench`).
4. **Hexagonal IP Dashboard API with Trace-Level Deduplication & Indexed Window Scans**:
   - Serve **`GET /api/v1/tenants/{tenant_id}/ip/dashboard?window=6h|24h|7d|30d`** via `apps/ip/packages/ip/src/ip/engine/adapters/inbound/api/routers/dashboard_router.py` guarded by `require_ip_permission(IpPermission.IP_TRACES_READ)`.
   - Keep **Control Plane (`global_db`)** (`connections`, `stitches`) strictly decoupled from **Sharded Data Plane (`ip_shard_*`)** (`inbound_records`, `replica_records`, `normalized_records`, `outbound_records`, `replica_rejections`, `normalization_rejections`, `quarantine_records`, `batch_manifests`, `workflow_runs`) via separate read ports inside `GetIpDashboardSummaryUseCase` — zero cross-database SQL joins.
   - Deduplicate Data Plane trace stage rows per `trace_id` via deterministic terminal-stage precedence in SQL/domain aggregation so a trace moving L1→L5 is never double-counted.
   - Add composite `(tenant_id, <timestamp_col> DESC)` indexes on the 7 Data Plane stage tables in `0001_engine_core_schema.py` + `infra/local/scripts/reconcile_schema_drift.py` (`--domain ip`).

---

## 2. Executive Gap Scorecard (Current Baseline vs. Gold Standard)

Verified baseline: `oxlint` reports **9 warnings** across `159` files, `tsc --noEmit` passes (`0` errors), and `vitest` runs `16` files / `137` static HTML assertions (`node` environment; modals & `CommandPalette` excluded from coverage).

| Dimension | Gold Standard Target | `@soopa/ip-ui` Today (Verified) | Severity |
|---|---|---|---|
| **Shell, Navigation & AuthZ** | Overview at `/tenant/ip`, Traces & Data Explorer in sidebar, centralized `FetchHttpClientAdapter` `onUnauthorized`, 4-Layer Local PDP `Capability` checks | `/tenant/ip` redirects to `/stitches`; Traces missing from sidebar; `onUnauthorized` & PDP capabilities omitted; synthetic `IpUserRole` toggle (`'customer' \| 'support'`) | **P0** |
| **Correctness & State** | Explicit `Result.ok` gating on every mutation, 3-state page gates (`isLoading` / `isError` / `!data`), `@soopa/ui` `projectPlatformResultQuery` | False-success toasts on failed Stitch toggle & custom entity create; infinite skeletons on 4 detail pages + `CreateConnectionModal`; broken `SUCCEEDED` & `ConnectionOverviewTab` status checks; cache key collision on `touRollups`; missing `runsAll` key; broken Data Explorer refresh | **P0** |
| **Design Tokens & Dark Mode** | Strictly `--status-{healthy,warning,critical,shadow,replay}-*` & semantic tokens verified across Light, `.dark`, and `prefers-contrast: more` | Undefined `status-attention-*` tokens; unreadable `bg-status-critical-fg text-white` in `.dark`; invisible `text-brand-ink` on `bg-primary`; hardcoded palette colors across active components | **P0 / P1** |
| **Clean V1 & Hygiene** | Zero `any`, zero legacy shims/aliases, modular files (<250–350 LOC), 0 `oxlint` warnings | Explicit `any` & hardcoded `'workflow.shopify_orders_to_sap'` in `RecordDetail.tsx` & `IpTraceWaterfallPage.tsx`; `Math.random()` token fallback & `try/catch` around hook in `SpecFormRenderer.tsx`; 2,678 LOC dead UI; `IpPageHeader` wrapper; 9 `oxlint` warnings | **P0 / P1** |
| **Shared `@soopa/ui` Primitives** | `PageHeader`, `TimeSeriesBarChart`, `AttemptTabStrip`, `DataTable` + facets/sort/pagination, `ConfirmActionDialog`, `useClipboardCopy`, `MonacoCodeViewer`, `react-hook-form` + `zod` | Zero adoption of `useClipboardCopy`, `ConfirmActionDialog`, `TimeSeriesBarChart`, `AttemptTabStrip`, `DataTableFacetedFilter`, `DataTablePagination`, `react-hook-form`; raw `<select>`, `<table>`, `<input type="checkbox">`, `<pre>`, nested `<button>` inside `<button>` | **P1** |
| **Testing & Coverage** | Backend Unit + Narrow PG Savepoint + Router AuthZ tests; Frontend `jsdom` + `@testing-library/react` DOM interaction tests; full modal coverage | 100% `renderToStaticMarkup` static HTML tests; `*Modal*.tsx` & `CommandPalette.tsx` excluded from coverage | **P1** |

---

## 3. System Topology & Backend Data Model Boundaries

```mermaid
flowchart LR
    Shell["Dashboard Shell (/tenant/ip/*)<br/>TenantSidebar + IpLayout"] -->|"token + capabilities + isPlatformAdmin + onUnauthorized"| Provider["IpUIProvider (@soopa/ip-ui)"]
    Provider -->|"Shared FetchHttpClientAdapter<br/>(centralized 401 -> onUnauthorized)"| API["unified-api (FastAPI)<br/>/api/v1/tenants/{tenant_id}/ip/*"]
    API -->|"require_ip_permission<br/>(4-Layer Local PDP)"| PDP["AuthzRuntimePort<br/>(ip:traces:read / ip:flows:* / ip:sync:trigger)"]
    API -->|"Co-located CQRS Use Case<br/>GetIpDashboardSummaryUseCase"| UC["IP Application Layer<br/>(Result[IpDashboardSummaryDTO, IpError])"]
    UC -->|"IpControlPlaneUnitOfWorkPort"| CP["global_db (Control Plane)<br/>connections · stitches"]
    UC -->|"IpDataPlaneUnitOfWorkProviderPort"| DP["ip_shard_* (Data Plane)<br/>inbound · replica · normalized · outbound ·<br/>rejections · quarantine · batch_manifests · workflow_runs"]
```

```mermaid
sequenceDiagram
    autonumber
    participant UI as IpOverviewPage (@soopa/ip-ui)
    participant API as dashboard_router.py
    participant PDP as require_ip_permission(IP_TRACES_READ)
    participant UC as GetIpDashboardSummaryUseCase
    participant CP as IpControlPlaneUoW (global_db)
    participant DP as IpDataPlaneUoW (ip_shard_*)

    UI->>API: GET /api/v1/tenants/{tenant_id}/ip/dashboard?window=24h
    API->>PDP: Check membership + ip:traces:read (fail-closed 503 if PDP incomplete)
    PDP-->>API: IdentityContext
    API->>UC: execute(GetIpDashboardSummaryQuery(tenant_id, window))
    par Bounded Reads (Zero Cross-DB Joins)
        UC->>CP: Fetch connection health counts + active stitch count
        CP-->>UC: ConnectionAndStitchHealth
    and Shard Trace Aggregation (1 Row per trace_id)
        UC->>DP: Aggregate window traces (KPIs, stage failures, UTC buckets, entity mix, attention & recent traces)
        DP-->>UC: IpTraceDashboardAggregation
    end
    UC-->>API: Result.ok(IpDashboardSummaryDTO) | Result.err(IpError)
    API-->>UI: 200 IpDashboardSummaryHttpResponse | from_ip_error()
```

---

## 4. Backend Specification: `GET /api/v1/tenants/{tenant_id}/ip/dashboard`

### 4.1 Pure Domain (`apps/ip/packages/ip/src/ip/engine/domain/trace/dashboard.py`)

- Reuses `seedwork.domain.time_series` (`RollingTimeWindow`, `TimeBucketGranularity`, `TimeWindowBounds`, `compute_rate_pct`, `fold_top_category_counts`, `resolve_time_window_bounds`, `truncate_to_utc_bucket`, `UNKNOWN_CATEGORY`, `OTHER_CATEGORY`) — zero duplicated bucketing helpers.
- Defines `@dataclass(frozen=True, kw_only=True)` domain structures:
  - `IpDashboardCriteria`: `tenant_id`, `window`, `granularity`, `created_after`, `created_before`, `stalled_cutoff`, `bucket_starts: tuple[datetime, ...]`, `stalled_threshold_minutes: int = 5`, `recent_limit: int = 10`, `entity_type_limit: int = 8`, `chart_entity_type_limit: int = 5`.
  - `IpStageFailureBreakdown`: `ingest: int = 0`, `replica: int = 0`, `normalize: int = 0`, `hydrate: int = 0`, `dispatch: int = 0`.
  - `IpTraceDashboardSummary`: `kpis`, `volume_series`, `entity_types`, `attention_traces`, `recent_traces`.
- Pure trace-level deduplication rule (mirroring `IP_TRACE_STAGE_SPECS` precedence):
  - When combining candidate stage records for a `trace_id` inside `[window_start, window_end)`, each unique `trace_id` receives a single canonical lifecycle status (`DELIVERED`, `PROCESSED`, `NORMALIZED`, `INGESTED`, `PENDING`, `RETRY_SCHEDULED`, `REJECTED`, `FAILED`, `DEAD_LETTERED`), terminal timestamp, primary layer, entity type (`canonical_type` or `stream` or `UNKNOWN`), and failing stage (`ingest`, `replica`, `normalize`, `hydrate`, `dispatch`).
  - `success_rate_pct = compute_rate_pct(succeeded_count, succeeded_count + failed_count)` where `succeeded_count = delivered_count + processed_count + normalized_terminal_count` (or cleanly settled traces vs failed traces) and `stalled_count` counts active `PENDING` / `INGESTED` / `RETRY_SCHEDULED` traces older than `stalled_cutoff`.

### 4.2 Bounded Ports & Co-located CQRS Use Case

- **Data Plane Port (`ip/engine/ports/outbound/trace_repository_port.py` or `TraceDashboardQueryPort`)**:
  - `async def get_dashboard_summary(self, criteria: IpDashboardCriteria) -> IpTraceDashboardAggregation: ...`
  - Explicit dot-notation SQLAlchemy mapping over Data Plane tables (`inbound_records`, `replica_records`, `normalized_records`, `outbound_records`, `replica_rejections`, `normalization_rejections`, `quarantine_records`, `batch_manifests`, `workflow_runs`). Zero `getattr()` loops.
- **Control Plane Port (`ip/engine/ports/outbound/uow.py` / existing `connections` & `stitches` repositories)**:
  - Lightweight aggregate count helper (`summarize_tenant_health(tenant_id)` + `count_active_by_tenant(tenant_id)`) yielding `total_connections_count`, `active_connections_count`, `attention_connections_count` (`PENDING_AUTH`, `ERROR`), and `active_stitches_count`.
- **Use Case (`ip/engine/application/use_cases/trace/get_ip_dashboard_summary_use_case.py`)**:
  - Co-located `GetIpDashboardSummaryQuery(tenant_id: str, window: RollingTimeWindow = RollingTimeWindow.HOURS_24, ...)`.
  - Co-located frozen DTOs (`IpDashboardKpisDTO`, `IpStageFailureBreakdownDTO`, `IpBucketEntityTypeCountDTO`, `IpVolumeSeriesBucketDTO`, `IpEntityTypeBreakdownDTO`, `IpDashboardSummaryDTO`).
  - Resolves tenant shard via `IpDataPlaneUnitOfWorkProviderPort.resolve_shard_info(query.tenant_id)` and returns `Result.err(IpError)` on missing/unknown tenant shards rather than raising exceptions.

### 4.3 HTTP Router & `Result` Error Taxonomy

- **Router**: `apps/ip/packages/ip/src/ip/engine/adapters/inbound/api/routers/dashboard_router.py` mounted in `ip/engine/module.py` at prefix `/api/v1/tenants/{tenant_id}/ip/dashboard`, query param `window: RollingTimeWindow = Query(RollingTimeWindow.HOURS_24)`.
- **Security**: `Depends(require_ip_permission(IpPermission.IP_TRACES_READ))` (`401` unauthenticated, `403` missing tenant/capability, `503` incomplete PDP runtime).
- **Domain Errors (`from_ip_error`)**: `NOT_FOUND` -> `404`, `VALIDATION_ERROR` -> `422`, `INTERNAL_ERROR` -> `500`.

### 4.4 Single-File Migration Indexes & Reconciler Parity

Amend `apps/ip/packages/ip/src/ip/engine/adapters/outbound/database/models/data_plane.py`, `migrations/tenant/versions/0001_engine_core_schema.py`, and `infra/local/scripts/reconcile_schema_drift.py` (`--domain ip`):
- `idx_inbound_tenant_received_at` on `inbound_records (tenant_id, received_at DESC)`
- `idx_replica_tenant_updated_at` on `replica_records (tenant_id, updated_at DESC)`
- `idx_norm_tenant_normalized_at` on `normalized_records (tenant_id, normalized_at DESC)`
- `idx_outbound_tenant_sent_at` on `outbound_records (tenant_id, sent_at DESC)`
- `idx_rejection_tenant_created_at` on `replica_rejections (tenant_id, created_at DESC)`
- `idx_norm_rej_tenant_created_at` on `normalization_rejections (tenant_id, created_at DESC)`
- `idx_wf_runs_tenant_created_at` on `workflow_runs (tenant_id, created_at DESC)`

---

## 5. Frontend Architecture: Routes, Query Keys & Invalidation Matrix

### 5.1 Dashboard Routes (`core/ucp/apps/dashboard/src/routes/_authenticated/tenant/ip/*`) & Sidebar

| Route Path | Component (`@soopa/ip-ui`) | Typed `validateSearch` Parser | Sidebar Group Item |
|---|---|---|---|
| `/tenant/ip` (`index.tsx`) | `IpOverviewPage` | — (local window state `6h\|24h\|7d\|30d`) | **IP Overview** (`LayoutDashboard`, `exact`) |
| `/tenant/ip/connections` | `IpConnectionsPage` | `parseIpConnectionsSearchParams` (`status?`, `q?`) | **Connections** (`LayoutGrid`) |
| `/tenant/ip/connections/new` | `CreateConnectionPage` | `appId?` | — (Full-page create view, zero form modal) |
| `/tenant/ip/connections/$connectionId` | `IpConnectionDetailPage` | `tab?` (`overview\|entities\|syncs\|simulator`) | — |
| `/tenant/ip/stitches` | `IpStitchesPage` | `parseIpStitchesSearchParams` (`state?`, `q?`) | **Stitches** (`Workflow`) |
| `/tenant/ip/stitches/new` | `CreateStitchPage` | — | — (Full-page create view, zero form modal) |
| `/tenant/ip/stitches/$stitchId/edit` | `EditStitchPage` | — | — (Full-page edit view, zero form modal) |
| `/tenant/ip/stitches/mapper` | `IpStitchFieldMapperPage` | `sourceConnectionId`, `stream`, `targetConnectionId`, `targetTopic` | — |
| `/tenant/ip/stitches/definitions/$workflowId` | `IpStitchDefinitionPage` | `traceId?`, `runId?`, `tab?` | — |
| `/tenant/ip/stitches/runs/$runId` | `IpStitchRunPage` | — | — |
| `/tenant/ip/traces` | `IpTracesTimelinePage` | `parseIpTracesSearchParams` (`q?`, `status?`, `replayedOnly?`) | **Traces** (`Activity`) |
| `/tenant/ip/traces/$traceId` | `IpTraceWaterfallPage` | — | — |
| `/tenant/ip/traces/$traceId/stitches` | `IpTraceStitchesPage` | — | — |
| `/tenant/ip/data-explorer` | `IpDataExplorerPage` | `parseIpDataExplorerSearchParams` (`tab?`, `connectionId?`, `stream?`) | **Data Explorer** (`Database`) |
| `/tenant/ip/transformations` | `IpTransformationsPage` | `connectionId?`, `stream?` | **Transformations** (`Sparkles`) |
| `/tenant/ip/intervals` | `IpIntervalStreamsPage` | `connectionId?`, `date?` | **Interval Streams** (`BarChart3`) |

> Note: Update `IpNavigationPort` to replace `toCommandCenter` → `toOverview`, delete `toRouteStitchMapper` & `toRouteStitchWorkbench`, and add `getTraceHref(traceId)` / `getStitchRunHref(runId)` / `getConnectionHref(connectionId)` for native `Cmd/Ctrl+Click` navigation on table rows.

### 5.2 Mutation → Query-Key Invalidation Matrix (`ipQueryKeys`)

| Mutation Hook | Invalidated `ipQueryKeys` Scopes (on `result.ok` only) |
|---|---|
| `useCreateConnectionMutation`, `useDeleteConnectionMutation`, `useRotateConnectionSecretMutation` | `connections.all(tenantId)`, `dashboard.all(tenantId)` |
| `useToggleConnectionEntityMutation`, `useDeleteConnectionEntityMutation`, `useDiscoverStreamsMutation` | `connections.entities(tenantId, connId)`, `connections.discoveredStreams(tenantId, connId)` |
| `useTriggerSyncRunMutation` | `syncRuns.all(tenantId, connId)`, `connections.detail(tenantId, connId)`, `dashboard.all(tenantId)` |
| `useRegisterStitchMutation`, `useUpdateStitchMutation`, `useToggleStitchStateMutation`, `useDeleteStitchMutation` | `stitches.list(tenantId)`, `stitches.detail(tenantId, id)`, `dashboard.all(tenantId)` |
| `useReplayTraceMutation`, `useModifyAndReplayTraceMutation`, `useBulkReplayTracesMutation` | `traces.all(tenantId)`, `traces.detail(tenantId, traceId, ...)`, `traces.lineage(tenantId, traceId)`, `dashboard.all(tenantId)` |
| `useSaveMappingSpecMutation`, `usePromoteTransformerMutation` | `mappingSpecs.all(tenantId)`, `transformations.transformers(tenantId)`, `transformations.byConnection(tenantId, connId)` |

---

## 6. Phased Execution Plan (Phase 1 → Phase 5)

```mermaid
flowchart LR
    P1["Phase 1<br/>Shared Network/Result,<br/>PDP, P0 Fixes & Pruning"] --> P2["Phase 2<br/>Backend /ip/dashboard API,<br/>Sidebar & IpOverviewPage"]
    P2 --> P3["Phase 3<br/>Semantic Tokens,<br/>@soopa/ui & A11y"]
    P3 --> P4["Phase 4<br/>God-File Split,<br/>RHF+Zod & URL Sync"]
    P4 --> P5["Phase 5<br/>Interactive RTL Tests<br/>& Full CI Gates"]
```

- **Phase 1 — Infrastructure Consolidation, PDP AuthZ, P0 Fixes & Deadwood Removal**:
  1. Add `onUnauthorized` to `@soopa/ui` `FetchHttpClientConfig` (`fetch-http-client.ts`) and simplify `EdiNetworkContext` (`createNetworkContext.tsx`) to use it directly (zero dual 401 wrappers).
  2. Delete `@soopa/ip-ui`'s `application/result-query-state.ts` and `application/mutation-telemetry.ts`; migrate all hooks to `@soopa/ui`'s `projectPlatformResultQuery` & `recordPlatformMutationOutcome`.
  3. Wire `useOnUnauthorized()` and `useCapabilities()` into `IpUIProvider` (`tenant/ip.tsx`), upgrade error fallback to `role="alert"` card, delete `domain/role.ts` + `userRole`/`defaultUserRole`, and enforce real PDP capabilities (`ip:records:raw:read`, `ip:sync:trigger`, `ip:flows:write`, `ip:flows:execute`).
  4. Fix all P0 mutation Result checks (`IpStitchesPage.tsx`, `IpStitchFieldMapperPage.tsx`), 3-state detail/modal gates (`IpTraceWaterfallPage`, `IpConnectionDetailPage`, `IpStitchDefinitionPage`, `IpStitchRunPage`, `CreateConnectionModal`, `IpTraceStitchesPage`, `ConnectionSyncRunsSection`, `DataExplorer`), status bugs (`status-attention-*`, `SUCCEEDED`, `ConnectionOverviewTab`, `StitchExecutionsTable` active contrast), `touRollups` cache key collision, `runsAll` key, `AbortSignal` forwarding, Data Explorer refresh, `RecordDetail` `any` + hardcoded demo workflow ID, and `SpecFormRenderer` hook/crypto bugs.
  5. Delete all 9 deprecated/shim UI files (**2,678 LOC**), delete `IpPageHeader.tsx`, delete legacy export aliases, delete dead tests, and fix all **9 `oxlint` warnings**.
- **Phase 2 — Backend `/ip/dashboard` API, Sidebar Navigation & `IpOverviewPage`**:
  1. Implement backend Domain (`seedwork.domain.time_series`), Port, Co-located Query Use Case, indexed SQLAlchemy Data Plane & Control Plane reads, tenant migration index updates + `reconcile_schema_drift.py`, and FastAPI router (`GET /api/v1/tenants/{tenant_id}/ip/dashboard`).
  2. Implement `DashboardRepositoryPort`, `HttpDashboardRepository`, `InMemoryDashboardRepository`, and `useIpDashboardQuery`.
  3. Rename `IpCommandCenterPage` → `IpOverviewPage`, wire `/tenant/ip` (`index.tsx`), update `TenantSidebar` (`IP Overview`, `Connections`, `Stitches`, `Traces`, `Data Explorer`, `Transformations`, `Interval Streams`) + `CommandPalette`, and build `IpOverviewPage` using `PageHeader`, clickable `StatCard`s, `TimeSeriesBarChart`, and `DataTable`.
- **Phase 3 — Semantic Tokens, `@soopa/ui` Primitives & A11y**:
  1. Eliminate all hardcoded Tailwind palette hits & `.dark` contrast bugs across active files; verify Light + `.dark` + `prefers-contrast: more`.
  2. Adopt `PageHeader` with `backButton`, `AttemptTabStrip`, `ConfirmActionDialog` (deletes + replay + disconnect + shadow promote), `useClipboardCopy`, `DataTableColumnHeader` / `DataTableFacetedFilter` / `DataTablePagination`, `MonacoCodeViewer`, `DescriptionList`, Radix `Select` / `Checkbox` / `TabsContent`.
  3. Fix nested `<button>` inside `<button>`, `<DialogDescription>`, `<Label>` / `aria-label`, focus-visible rings, `useId()` SVG markers, emoji removal, hardcoded `$`, responsive filters, modal-scoped error banner, and async `activeVersion` sync.
- **Phase 4 — Zero Form Modals, God-File Decomposition, `react-hook-form` + `zod` & URL Search Sync**:
  1. **Zero Form-Modal Standard (Platform & EDI Parity)**: Eliminate all form `<Dialog>` modals across `@soopa/ip-ui`:
     - Replace `CreateConnectionModal` → full-page `CreateConnectionPage` (`/tenant/ip/connections/new`), `RegisterStitchModal`/`EditStitchModal` → full-page `CreateStitchPage` (`/tenant/ip/stitches/new`) & `EditStitchPage` (`/tenant/ip/stitches/$stitchId/edit`), and `CreateSimulatorEntityModal` → full-page `SimulatorEntityFormView` using `PageHeader` + `FormSection`.
     - Replace contextual form dialogs (`ConfigureTransformation`, `DispatchCanonicalEvent`, `DestinationSchema`, `SettlementReceipt`) with right-hand `Sheet` drawers (`side="right"`).
     - Reserve `<ConfirmActionDialog>` strictly for destructive/high-impact confirmations (and shared `ReplayPayloadDialog` for `strace` replay).
  2. Decompose `RecordDetail` (`1,288`), `IpStitchFieldMapperPage` (`1,214`), `CreateSimulatorEntityModal` (`1,071`), `ConnectionEntitiesSyncTab` (`1,023`), and `StitchModals` (`717`) into clean <350 LOC modules.
  3. Standardize forms onto `react-hook-form` + `@hookform/resolvers` + `zod` + `FormSection`.
  4. Export typed `validateSearch` parsers & `get*Href` builders across all IP routes.
- **Phase 5 — Interactive Testing (`@testing-library/react`), Coverage & Full Gates**:
  1. Add `jsdom`, `@testing-library/react`, `@testing-library/user-event` + `test:coverage` to `apps/ip/packages/ui/package.json`; remove `**/*Modal*.tsx` and `CommandPalette.tsx` exclusions from `vitest.config.mjs`.
  2. Write Backend Unit (`test_ip_trace_dashboard.py`, `test_get_ip_dashboard_summary_use_case.py`), Narrow PG Savepoint Integration (`test_ip_dashboard_query.py`), Router AuthZ (`test_ip_dashboard_router.py`), and Frontend RTL interaction tests.

---

## 7. Full Verification Matrix (Zero-Tolerance Gate)

| Suite | Command | Pass Criterion |
|---|---|---|
| **Python Lint & Types** | `.venv/bin/ruff format --check` · `.venv/bin/ruff check` · `.venv/bin/mypy` · `.venv/bin/tach check` | 0 warnings, 0 type suppressions, 0 boundary violations |
| **Python Unit & Integration** | `run_in_test_env.py --domains platform,ip -- .venv/bin/pytest apps/ip/packages/ip/tests` | All dashboard unit, narrow PG savepoint, & router AuthZ tests green |
| **Shared UI Package** | `pnpm --filter @soopa/ui lint && typecheck && test && build` | 0 warnings, 0 errors |
| **EDI UI Package** | `pnpm --filter @soopa/edi-ui lint && typecheck && test && build` | 0 warnings, 0 errors (shared `FetchHttpClientAdapter` 401 parity) |
| **IP UI Package & Coverage** | `pnpm --filter @soopa/ip-ui lint && typecheck && test:coverage && build` | 0 `oxlint` warnings, 0 `tsc` errors, coverage thresholds met with zero modal/palette exclusions |
| **Dashboard Host App** | `pnpm --filter @soopa/dashboard lint && typecheck && test && build` | `tsr generate`, 0 errors, green tests & production build |
| **Static Security & Architecture** | Semgrep (`enterprise-rules.yml` + `semgrep-architecture.yml`) | 0 findings |
