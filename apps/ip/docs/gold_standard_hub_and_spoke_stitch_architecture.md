# Gold Standard Hub-and-Spoke Pure-Python Stitch Architecture

**Status:** Approved & Phase 1 Implemented (Clean V1)  
**Bounded Context:** Integration Platform (`apps/ip`) + Platform Orchestration (`core/platform/packages/orchestration`)  
**Supersedes:** Legacy `NodeDefinition`, `UniversalPipelineCompiler`, `StitchTaskConfig`, 10 generic `*_step_handler.py` wrappers, and static `FlowSpec` / `FunctionStep` / `StepCodec` ceremony.

---

## 1. Executive Summary & Core Architectural Laws

This document defines the **Clean-V1 Hub-and-Spoke Pure-Python Stitch Architecture** for Soopa Integration Platform (IP).

### Three Clean Concepts Only — Zero Ceremony

1. **The Hub (Existing Fused L1 → L2+L3 Engine + GEM):**
   - Archives immutable raw payloads (`inbound_records` + S3 + SHA-256), writes L2 `replica_records`, runs L3 normalizers (when canonicalization adds value) in **one ACID transaction** (`ProcessInboundRangeUseCase`) or streaming batch pipeline (`ProcessIntervalBatchUseCase`), and emits canonical Hub events (`tms.vendor.upserted`, `tms.vendor_invoice.upserted`, `energy.intervals.normalized`, `command.mdm.hes_extract`).
   - *Note:* L3 Normalization is optional for self-service 1-to-1 integrations (which may stitch directly off L2 `replica.*` events) and used where multi-source convergence (`Itron + Landis + Siemens → MDM`) or turnkey vertical libraries (`Any TMS → Any ERP`) pay off.
2. **The Stitch (The Arrow `---->` — Declarative JSON in Control Plane DB `ip.stitches`):**
   - **Not Python code — pure declarative configuration** replicated to tenant shards over Queue-Free HTTPS/SSE Dynamic Watch (`IP_REPLICATION_GRAPH`, `include_shared=False`).
   - Binds a **Trigger Event** + **Recursive Boolean Condition Tree (`all` / `any` / `not`)** + **Target Connection** → **Registered Handler ID**.
   - **One Stitch = One Responsibility. Zero business logic inside any Stitch.**
   - Tenants/Admins/Support can create, edit conditions, bind connections, or pause/resume Stitches live with zero code deployments.
3. **Plain Sync Python Handlers (`HandlerRegistry` + `JobHandlerExecutor`):**
   - Solution Engineers write **normal, plain sync `def` Python functions** receiving the **typed canonical DTO** (`CanonicalVendorDTO`, `CanonicalVendorInvoiceDTO`, `MdmExtractCommand`, `NormalizedIntervalBatchRef`) plus only the narrow sync tools they need (`qb`, `gem`, `sftp`, `blobs`, `kafka`, `jobs`).
   - **Zero `async`/`await` required** (plain `def` runs in `asyncio.to_thread` with a thread-safe `asyncio.run_coroutine_threadsafe` bridge onto the worker's main event loop; `async def` is also supported natively).
   - **Zero `FlowSpec`, zero `FunctionStep`, zero `StepCodec`, zero `StitchEvent`, zero `StitchRuntime` / `ctx` / `env`, zero manual `gem.link(...)`, zero `eval()` / `exec()`.**
   - The Engine does **not** know what any handler does internally — it simply evaluates Stitch conditions, enqueues a durable PostgreSQL job, executes the handler across a strict 3-phase transaction boundary with live lease heartbeats, and handles retries, rate limits, GEM wait/wakeup, L5 audit, and 1-click Support replay automatically.

---

## 2. System Topology (30,000-Foot View)

```mermaid
flowchart LR
    subgraph Sources["External Sources and Commands"]
        REV["Revenova TMS (Salesforce)"]
        HES["Multi-HES (Itron / Landis+Gyr / Siemens)"]
        MDM["MDM Command API"]
    end

    subgraph Hub["1. THE HUB — Existing Fused Engine Pipeline (L1 -> L2+L3 ACID)"]
        L1["L1 Raw Ingest (inbound_records + S3 + SHA-256)"]
        L23["Fused L2 Replica + Optional L3 Normalizer (1 ACID Tx / Batch)"]
        CAN["Hub Events + Canonical Tables + GEM Crosswalk"]
        L1 --> L23 --> CAN
    end

    subgraph Arrows["2. STITCHES — Declarative JSON Arrows (Control Plane SSE -> Data Plane)"]
        S1["Stitch: Vendor -> QB (tms.vendor.upserted)"]
        S2["Stitch: Invoice -> QB (APPROVED and USD)"]
        S3["Stitch: Invoice -> SFTP (attachments.length > 0)"]
        S4["Stitch: MDM Extract -> HES (command.mdm.hes_extract)"]
        S5["Stitch: Intervals -> Kafka (valid_count > 0)"]
    end

    subgraph Handlers["3. PLAIN PYTHON HANDLERS — Postgres Durable Job Queue"]
        H1["upsert_vendor_to_qb (auto GEM link)"]
        H2["upsert_bill_to_qb (WaitForGem + auto GEM link)"]
        H3["export_invoice_docs_to_sftp (S3 merge + SFTP)"]
        H4["mdm_hes_extract -> jobs.spawn(dispatch_hes_slice)"]
        H5["publish_intervals_to_kafka"]
    end

    REV --> L1
    HES --> L1
    MDM --> CAN

    CAN --> S1 --> H1
    CAN --> S2 --> H2
    CAN --> S3 --> H3
    CAN --> S4 --> H4
    CAN --> S5 --> H5
    H4 -. "Async HES Callbacks / Files" .-> L1
```

---

## 3. Module Boundaries, Domain Purity & `tach.toml` IoC Architecture

Responsibilities are strictly partitioned across **three acyclic layers** enforced by `tach check` and `test_engine_domain_purity.py`:

```mermaid
flowchart TD
    SOL["Layer 3: apps/ip/src/ip/solutions (TMS and Energy Plain Python Handlers)"]
    ENG["Layer 2: apps/ip/src/ip/engine (Vertical-Agnostic IP Engine)"]
    ORCH["Layer 1: core/platform/packages/orchestration (100% Generic Postgres Job Queue)"]

    SOL -->|"1-line bootstrap.py bindings into IpHandlerRegistry"| ENG
    SOL -->|"uses HandlerPriority"| ORCH
    ENG -->|"implements IpHandlerRegistry, SyncPortBridge, GemDependencyCoordinator"| ORCH
```

| Layer | Package | Strict Purity Boundary | Owns |
|---|---|---|---|
| **Layer 1 (Platform)** | `core/platform/packages/orchestration` | **100% domain-agnostic.** Zero references to `ip`, `stitch`, `gem`, `connection`, `outbound_records`, or any vertical. | `HandlerSpec`, `HandlerRegistryPort`, `InMemoryHandlerRegistry`, `JobHandlerExecutor` (3-phase tx boundary + live lease heartbeat + `>64 KB` S3 spillover + `asyncio.to_thread`), and existing Postgres durable queue/lease/retry/rate-limit/match tables (`workflow_*`). |
| **Layer 2 (IP Engine)** | `apps/ip/packages/ip/src/ip/engine` | **100% vertical-agnostic** (enforced by `test_engine_domain_purity.py` — zero `itron`, `mercurygate`, `meter`, `kwh`, `tms_*`, `mdm_*`, `energy_*`). | Fused L1 → L2+L3 pipeline, `Stitch` aggregate, recursive `ConditionGroup` (`all`/`any`/`not`) + `FilterPredicate`, `StitchRoutingDecision` (`ip_srd_*`), `IP_REPLICATION_GRAPH` + `IpConfigCatalogProvider`, local-only `DispatchCanonicalEventToStitchesUseCase`, `GemDependencyCoordinator` (`pg_advisory_xact_lock` + `DEPENDENCY_TIMEOUT`), sync developer ports (`handler_ports.py`), `SyncPortBridge`, `IpHandlerRegistry`. |
| **Layer 3 (Solutions)** | `apps/ip/packages/ip/src/ip/solutions` | Vertical business logic only (`domains/tms/`, `domains/energy/`). Zero direct DB/ORM/HTTP client instantiation. | Typed canonical DTOs (`CanonicalVendorDTO`, `CanonicalVendorInvoiceDTO`), pure normalizers, plain sync `def` handlers (`handlers.py`), and 1-line Composition Root bindings (`bootstrap.py`). |

---

## 4. Bounded Contexts, Declarative Stitches & Config Sync

### 4.1 Control Plane vs. Sharded Data Plane Ownership (`IP_REPLICATION_GRAPH`)

All ID prefixes align verbatim with `IpIdPrefix` in `apps/ip/packages/ip/src/ip/engine/domain/enums.py`:

| Entity | Plane | Replicated via `IP_REPLICATION_GRAPH`? | ID Prefix | Purpose |
|---|---|---|---|---|
| `Connection` | Control Plane (`global_db`) | **Yes — Layer 0** (`CONNECTION`, `include_shared=False`, non-secret metadata only) | `ip_conn_` | Tenant-scoped external connection metadata; encrypted secrets stay in `secret_store`. |
| `MappingSpec` | Control Plane (`global_db`) | **Yes — Layer 0** (`MAPPING_SPEC`, `include_shared=False`) | `ip_fmap_` | Optional No-Code Visual Field Mapper attached to a Stitch. |
| `ConnectionPolicy` | Control Plane (`global_db`) | **Yes — Layer 1** (`CONNECTION_POLICY`, FK → `CONNECTION`, `include_shared=False`) | `ip_cpol_` | Per-connection RPM rate limits, concurrency caps, and backoff policies. |
| `Stitch` | Control Plane (`global_db`) | **Yes — Layer 1** (`STITCH`, FK → `CONNECTION` `ON DELETE RESTRICT`, `MAPPING_SPEC`, **`include_shared=False`**) | `ip_stch_` | Declarative JSON Arrow: binds `canonical_event_type` + recursive `condition` (`all`/`any`/`not`) + `target_connection_id` + `target_workflow_id` (handler ID) + `is_active`. |
| `HandlerSpec` (Code Registry) | In-Process Code (Composition Root) | No (deployed in worker container) | N/A | String handler ID (`"qb.upsert_bill"`) → plain Python callable + UI metadata (`name`, `description`, `priority`, `tags=("gem",)` via `IpHandlerRegistry(..., uses_gem=True)`). |
| `WorkflowRun` / `WorkflowStepRun` | Sharded Data Plane (`ip_shard_*`) | No | `wf_run_` / `wf_step_` | Domain-agnostic durable Postgres job record (`trigger_id`, `resource_scope_id`, `parent_step_run_id`, `trace_id`, `correlation_id`, `stage="EXECUTE"`, `duration_ms`). |
| `StitchRoutingDecision` | Sharded Data Plane (`ip_shard_*`) | No | `ip_srd_` | Range-partition-ready audit log (`PRIMARY KEY (id, created_at)`) recording `MATCHED`, `FILTERED` (exact mismatch reason), or `FAILED` for every active subscribed Stitch. |

#### Non-Negotiable Config Sync & Referential Integrity Laws
1. **Kahn Topological Streaming (`IP_REPLICATION_GRAPH`):** `IpConfigCatalogProvider` streams Layer 0 (`CONNECTION`, `MAPPING_SPEC`) strictly before Layer 1 (`CONNECTION_POLICY`, `STITCH`); all 4 Control Plane repositories emit `config_changelog` SSE deltas on save & delete.
2. **Strict Tenant Isolation (`include_shared=False`):** Both snapshots AND incremental deltas (`get_deltas_since`) enforce `tenant_id == requested_tenant_id` — `PLATFORM_TENANT_ID` blueprint rows NEVER leak onto tenant shards or tenant event dispatch.
3. **Zero Control Plane Fallback in Data Plane Dispatch:** `DispatchCanonicalEventToStitchesUseCase` reads **100% locally** from the tenant shard's replicated `StitchCatalogRegistryPort` — zero cross-plane DB round-trips, with fault-isolated per-Stitch fan-out.
4. **Connection Deletion Guard:** `ip.stitches.target_connection_id` enforces `ON DELETE RESTRICT` against `ip.connections(id)` (with index `ix_ip_stitches_target_connection_id`) and `DeleteConnectionUseCase` returns `409 Conflict` listing referencing Stitch IDs.

### 4.2 Exact Stitch JSON Contract (Including Complex Recursive Conditions)

Stitches store a single canonical recursive `condition` JSONB column (`FilterPredicate` or nested `ConditionGroup` with `all` / `any` / `not`) with zero `eval()` / `exec()`:

```json
{
  "id": "ip_stch_invoice_qb",
  "tenant_id": "ten_acme",
  "name": "Vendor Invoice -> QuickBooks Bill",
  "canonical_event_type": "tms.vendor_invoice.upserted",
  "condition": {
    "any": [
      {
        "all": [
          { "field": "status", "op": "EQ", "value": "APPROVED" },
          { "field": "currency", "op": "EQ", "value": "USD" },
          { "field": "total_amount", "op": "GTE", "value": 1000 }
        ]
      },
      {
        "all": [
          { "field": "priority", "op": "EQ", "value": "URGENT" },
          { "not": { "field": "vendor_tier", "op": "EQ", "value": "BLOCKED" } }
        ]
      }
    ]
  },
  "target_workflow_id": "qb.upsert_bill",
  "target_connection_id": "ip_conn_qb_prod",
  "idempotency_key_field": "source_id",
  "is_active": true
}
```

Supported operators: `EQ`, `NEQ`, `IN`, `NOT_IN`, `GT`, `GTE`, `LT`, `LTE`, `EXISTS`, `IS_NON_EMPTY`, `CONTAINS`, `STARTS_WITH`, plus dot-path navigation (`meta.region`, `attachment_urls.length`; explicit dict keys such as `package.length` always take precedence over virtual `.length`).

---

## 5. Durable Job Execution Engine Mechanics (Existing Postgres Queue — Zero Celery/Redis)

We reuse 100% of our existing PostgreSQL-native durable queue in `core/platform/packages/orchestration` (`workflow_queue_items`, `workflow_paused_queue_items`, `workflow_active_leases`, `workflow_rate_limit_buckets`, `workflow_concurrency_slots`, `workflow_idempotency_keys`, `workflow_matches`, `workflow_payloads`) — **zero Redis, zero RabbitMQ, zero Celery**.

### 5.1 Strict 3-Phase Execution Boundary, Sync Bridge & Live Lease Heartbeat

```mermaid
sequenceDiagram
    participant W as Orchestrator Worker (asyncio)
    participant TH as Worker Thread (sync def)
    participant DB as Tenant Shard Postgres
    participant S3 as Tiered S3 Storage
    participant EXT as External System (QB / SFTP / HES / Kafka)

    Note over W,DB: PHASE 1 — Short Claim and Load (<5ms, COMMIT)
    W->>DB: BEGIN: Claim workflow_queue_items (FOR UPDATE SKIP LOCKED + fair tenant cap)
    W->>DB: Acquire workflow_active_leases (fencing retry_count) + load input ref -> COMMIT

    Note over W,EXT: PHASE 2 — External Execution (ZERO DB Connections Held)
    opt Input spilled (>64 KB)
        W->>S3: Hydrate JSON bytes via s3_uri
    end
    par Live Async Lease Heartbeat (every lease_ttl / 3)
        W->>DB: renew_lease (short separate tx)
    and Sync Handler Execution
        W->>TH: asyncio.to_thread(handler_fn, typed_dto, sync_ports)
        TH->>W: SyncPortBridge -> run_coroutine_threadsafe(http/sftp/gem/jobs, loop)
        W->>EXT: Execute I/O (Idempotency-Key = "{run_id}:{handler_id}")
        EXT-->>TH: DeliveryResult / WaitForGem / RetryLater
    end
    opt Output > 64 KB
        W->>S3: Spill serialized output -> s3_uri + sha256 + byte_size
    end

    Note over W,DB: PHASE 3 — Short Atomic Fencing Commit (<5ms, COMMIT)
    W->>DB: BEGIN: Verify fencing retry_count (anti-zombie guard)
    W->>DB: Persist output/spilled ref + duration_ms (L5 outbound_records wired in Phase 2/3)
    opt HandlerTag.GEM_LINK in tags and DeliveryResult.external_id present
        W->>DB: pg_advisory_xact_lock -> upsert GEM -> wake all matching WAITING jobs
    end
    W->>DB: COMMIT
```

### 5.2 Race-Free Atomic GEM Wait, Automatic Linking & Bounded Timeout

1. **Waiter (`upsert_bill_to_qb` returns `WaitForGem("vendor", invoice.vendor_account_id)`):**
   - No hidden exceptions — explicit return value (100% `AGENTS.md` compliant & trivially unit-testable).
   - `JobHandlerExecutor._commit_waiting` acquires 64-bit `pg_advisory_xact_lock(hashtextextended(f"{tenant_id}:gem:{entity}:{source_conn}:{source_id}:{dest_conn}", 0))` → calls `DependencyReadinessPort.is_ready_in_uow(...)` **under the lock** → if the mapping already arrived between Phase 2 and Phase 3, re-enqueues `READY` immediately (zero lost wakeups); if still absent, parks `WAITING` (bumping fencing `retry_count += 1` without consuming `app_retry_count`), releases concurrency slots so the waiter never deadlocks its waker, saves `workflow_matches` with BOTH `CANONICAL_EVENT(action=QUEUE)` and `SLEEP(WAIT_TIMEOUT, action=CANCEL)`, and enqueues `QueueItemKind.WAIT_TIMEOUT` at `now + timeout`.
2. **Waker (`upsert_vendor_to_qb` returns `DeliveryResult(external_id="QB_VEND_88")`):**
   - The developer **never writes `gem.link(...)`**.
   - Inside `CompleteStepUseCase`'s Phase 3 transaction (BEFORE `COMMIT`), `GemDependencyCoordinator.on_completed_in_uow(...)` acquires the identical 64-bit `pg_advisory_xact_lock` → upserts `global_entity_map` (scoped by multi-destination unique index `uq_ip_entity_map_source_dest`) → resolves matching `workflow_matches` → flips all waiting `upsert_bill_to_qb` jobs to `READY` in one ACID transaction.
3. **Bounded Timeout (`WAIT_TIMEOUT` + Fallback Sweeper):**
   - When `now + timeout` elapses, `ClaimStepsUseCase` fires the scheduled `QueueItemKind.WAIT_TIMEOUT` item via `ResolveMatchConditionsUseCase`, transitioning the parked job to `TIMED_OUT` / `FAILED` with `failure_code = "DEPENDENCY_TIMEOUT"` and releasing concurrency & idempotency keys. `GemDependencyCoordinator.expire_timed_out_waits(...)` serves as an advisory-locked fallback sweeper that marks matches `is_satisfied = True` so no stale row can ever starve the sweeper.

### 5.3 Production Scalability & Operational Invariants
- **Payload Claim-Check Spillover (`64 KB` Ceiling):** Payloads `>64 KB` transparently spill to tenant-scoped S3 (`PayloadBlobStorePort`), storing only `s3_uri`, `sha256`, and `size_bytes` in `workflow_payloads`.
- **Batch vs. Record Granularity Law:** Transactional ERP handlers run `1 Job` per canonical entity; high-volume telemetry (Energy AMI/HES) **always** runs `1 Job` per `BatchManifest` (`10k–50k` readings) — never `1 Job` per reading.
- **Priority Bulkheads & Noisy-Neighbor Fairness:** Same Docker image deployed into `ip-orchestrator-realtime` (`HandlerPriority.REALTIME`) vs. `ip-orchestrator-bulk` (`HandlerPriority.BULK`), backed by per-connection `workflow_rate_limit_buckets`, per-tenant `workflow_concurrency_slots`, and physical `ip_shard_*` isolation.
- **Idempotent Child Fan-Out & Delayed Timers:** `jobs.spawn(..., idempotency_key=...)` and `jobs.schedule_delayed(..., delay=...)` use `workflow_idempotency_keys` (`ON CONFLICT DO NOTHING`) so mid-loop worker crashes never create duplicate downstream calls.
- **Chunked Retention Hygiene:** `IP_DATA_RETENTION_CLEANUP` purges expired `ip_stitch_routing_decisions` per tenant (RLS-safe composite-PK batch deletes) in `LIMIT` chunks with `await asyncio.sleep(0.1)` (workflow partition pruning scheduled in Phase 2).

---

## 6. Complete Reference Vertical #1: TMS (Revenova → QuickBooks + Partner SFTP)

### 6.1 Solution Engineer Code (`apps/ip/packages/ip/src/ip/solutions/domains/tms/`)

**`handlers.py`** *(100% plain sync Python, typed canonical DTOs, zero `async/await`, zero `FlowSpec`, zero `gem.link`):*
```python
def upsert_vendor_to_qb(vendor: CanonicalVendorDTO, qb: HttpClient) -> DeliveryResult:
    return qb.upsert("/vendor", {
        "DisplayName": vendor.name,
        "TaxIdentifier": vendor.tax_id,
    })


def upsert_bill_to_qb(
    invoice: CanonicalVendorInvoiceDTO, gem: GemReader, qb: HttpClient
) -> DeliveryResult | WaitForGem:
    vendor_id = gem.get_id("vendor", invoice.vendor_account_id)
    if vendor_id is None:
        return WaitForGem("vendor", invoice.vendor_account_id)
    return qb.upsert("/bill", {
        "VendorRef": {"value": vendor_id},
        "DocNumber": invoice.invoice_number,
        "TotalAmt": str(invoice.total_amount),
    })


def export_invoice_docs_to_sftp(
    invoice: CanonicalVendorInvoiceDTO, storage: BlobStorage, sftp: SftpClient
) -> DeliveryResult:
    bundle = storage.merge_pdfs(
        urls=invoice.attachment_urls,
        filename=f"{invoice.invoice_number}.pdf",
    )
    return sftp.upload(bundle)
```

**`bootstrap.py`** *(1-line Composition Root registrations — 100% `mypy`-static, zero reflection):*
```python
registry.register(
    "qb.upsert_vendor",
    lambda data, p: upsert_vendor_to_qb(CanonicalVendorDTO.from_dict(data), p.http),
    name="Upsert Vendor to QuickBooks",
    tags=(HandlerTag.GEM_LINK,),
)
registry.register(
    "qb.upsert_bill",
    lambda data, p: upsert_bill_to_qb(CanonicalVendorInvoiceDTO.from_dict(data), p.gem, p.http),
    name="Upsert Bill to QuickBooks",
    tags=(HandlerTag.GEM_LINK,),
)
registry.register(
    "sftp.export_invoice_docs",
    lambda data, p: export_invoice_docs_to_sftp(
        CanonicalVendorInvoiceDTO.from_dict(data), p.blobs, p.sftp
    ),
    name="Export Invoice Docs to SFTP",
)
```

### 6.2 Tenant Stitches (Declarative Arrows in `ip.stitches`)

| Stitch Name | Trigger Event | Condition / Predicates | Handler ID | Connection |
|---|---|---|---|---|
| `Vendor → QuickBooks` | `tms.vendor.upserted` | *(none)* | `qb.upsert_vendor` | `ip_conn_qb_prod` |
| `Vendor Invoice → QB Bill` | `tms.vendor_invoice.upserted` | `status == "APPROVED" AND currency == "USD"` | `qb.upsert_bill` | `ip_conn_qb_prod` |
| `Vendor Invoice → Partner SFTP` | `tms.vendor_invoice.upserted` | `attachment_urls.length > 0` | `sftp.export_invoice_docs` | `ip_conn_partner_sftp` |

---

## 7. Complete Reference Vertical #2: Energy (MDM → Multi-HES → Kafka + Outage Saga)

### 7.1 Solution Engineer Code (`apps/ip/packages/ip/src/ip/solutions/domains/energy/handlers.py`)

```python
def mdm_hes_extract(cmd: MdmExtractCommandDTO, jobs: JobSpawner) -> DeliveryResult:
    """Fans out a multi-day, multi-HES MDM request into isolated per-HES day slice jobs."""
    spawned = 0
    for target in cmd.hes_targets:
        for day in slice_daily(cmd.start_time, cmd.end_time):
            slice_key = day.start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            jobs.spawn(
                handler_id="energy.dispatch_hes_slice",
                connection_id=target.connection_id,
                concurrency_key=f"hes:{target.connection_id}",
                payload=HesSliceJobDTO(
                    correlation_id=cmd.correlation_id,
                    hes_connection=target.connection_id,
                    vendor=target.vendor,
                    slice_start=day.start,
                    slice_end=day.end,
                    meter_ids=cmd.meter_ids,
                ).to_dict(),
                idempotency_key=f"{cmd.correlation_id}:{target.connection_id}:{slice_key}",
            )
            spawned += 1
    return DeliveryResult(metadata={"spawned_slices": spawned})


def dispatch_hes_slice(job: HesSliceJobDTO, hes: HttpClient) -> DeliveryResult:
    """Builds vendor-specific SOAP (Itron), REST (Landis+Gyr), or XML (Siemens) request and sends."""
    return hes.send(build_hes_extract_request(job))


def publish_intervals_to_kafka(
    batch: NormalizedIntervalBatchRefDTO,
    kafka: KafkaProducer,
    *,
    blobs: BlobStorage | None = None,
) -> DeliveryResult | None:
    """Streams normalized intervals immediately to MDM Kafka topic (with optional claim-check hydration)."""
    records = _hydrate_interval_records(batch, blobs)
    if not records:
        return None
    return kafka.publish_batch(
        topic="mdm.meter_readings.inbound",
        partition_key_field="meter_id",
        records=records,
        headers={"correlation_id": batch.correlation_id, "source_hes": batch.source_app},
    )
```

*(Multi-hour Outage Restoration works cleanly with 2 event-driven Stitches + `jobs.schedule_delayed("energy.check_outage_escalation", delay=timedelta(hours=4), ...)` — zero sleeping state machines.)*

### 7.2 Tenant Stitches (Only 2 Arrows for the Full MDM ↔ Multi-HES ↔ Kafka Round-Trip)

| Stitch Name | Trigger Event | Condition | Handler ID | Connection |
|---|---|---|---|---|
| `MDM Extract → HES` | `command.mdm.hes_extract` | *(none)* | `energy.mdm_hes_extract` | *(resolved per slice from `hes_connection`)* |
| `HES Intervals → MDM Kafka` | `energy.intervals.normalized` | `valid_count > 0` | `energy.publish_intervals_kafka` | `ip_conn_kafka_mdm` |

---

## 8. Database Schema & Migration Impact (Single Dev Migration Files Amended In Place)

1. **Control Plane (`global_db` — `0001_initial_global_schema.py`):**
   - `ip.stitches`: `target_connection_id VARCHAR(64) NULL REFERENCES ip.connections(id) ON DELETE RESTRICT` (+ index `ix_ip_stitches_target_connection_id`), `mapping_spec_id REFERENCES ip.mapping_specs(id) ON DELETE SET NULL`, `condition JSONB NULL`, plus explicit `idempotency_key_field`, `concurrency_key_field`, and `linked_stitch_id` columns (zero `__*__` magic-key smuggling).
   - Drop obsolete `ip.stitch_task_configs` table in Phase 2.
2. **Sharded Data Plane (`ip_shard_*` — `0001_engine_core_schema.py`):**
   - `global_entity_map`: multi-destination functional unique index `uq_ip_entity_map_source_dest` on `(tenant_id, entity_domain, source_connection_id, source_entity_id, COALESCE(dest_connection_id, ''))` + lookup index `idx_entity_map_dest_lookup`.
   - `ip_stitch_routing_decisions`: `PRIMARY KEY (id, created_at)` with RLS and indexes `(tenant_id, trace_id, created_at)`, `(tenant_id, correlation_id, created_at)`, and `(tenant_id, created_at DESC)` (purged in chunked batches by `ip-dp-jobs-worker`).
   - `workflow_runs`: generic `trigger_id`, `resource_scope_id`, `parent_step_run_id`.
   - `workflow_step_runs`: `stage` (default `'EXECUTE'`), `duration_ms`, `expected_children`, `completed_children`, `failed_children`.
   - `workflow_match_conditions`: `event_key VARCHAR(512)`.
   - `workflow_payloads`: `sha256` alongside existing `external_ref` and `size_bytes`.

---

## 9. Phased Rollout Plan

> **No Pulumi Stateful Infra changes are required** — runs 100% on existing PostgreSQL (`global_db` + `ip_shard_*`), S3 tiered storage, PostgreSQL Pub/Sub (`db://`), and existing containers.

- **Phase 1 (COMPLETED & ARCHITECT-AUDITED ✅):** Domain-agnostic `HandlerSpec`, `HandlerRegistryPort`, `InMemoryHandlerRegistry`, concurrent `JobHandlerExecutor` (3-phase tx, per-phase fresh `AsyncSession`, resilient async lease heartbeat + fencing-loss cancellation + `spec.timeout`, `>64 KB` SHA-256 verified + `attempt_id`-fenced S3 spillover, `ForEach` success & failure rollup), `IpHandlerRegistry` (non-2xx retry/terminal translation), deadlock/timeout-guarded `SyncPortBridge`, single-column recursive `ConditionGroup` (`all`/`any`/`not`) + `FilterPredicate`, `StitchRoutingDecision` (`ip_srd_*`) + chunked retention, single-session `GemDependencyCoordinator` (64-bit `hashtextextended` lock, under-lock re-check, atomic in-tx GEM auto-link + wakeup, `WAIT_TIMEOUT` → `DEPENDENCY_TIMEOUT`, multi-destination GEM unique index), `IP_REPLICATION_GRAPH` + `include_shared=False` Config Sync (snapshots + deltas for all 4 entities), `DeleteConnectionUseCase` `409 Conflict` guard, live worker wiring in `IpStitchWorkerTickAdapter`, and single dev migrations amended in place.
- **Phase 2 (COMPLETED ✅):** Deleted all legacy static DAG plumbing (`UniversalPipelineCompiler`, `StitchTaskConfig` table/router/use-cases/model/repo, all 11 legacy `*_step_handler.py` wrappers & shims, `ExecuteStitchWorkerTickUseCase`, `StitchStepType`, `domain/stitch/steps/*`, deprecated `ip/sdk/decorators.py`, 497-line `hes_historical_extraction.py`, `outage_restoration.py`, `meter_reading_erp_sync.py`); simplified `IpStitchWorkerTickAdapter` to 100% pure `JobHandlerExecutor` execution; added native `StartRunCommand.delay` for durable delayed jobs; built Composition-Root `create_ip_handler_ports_factory` (`ip_handler_ports_adapter.py`); and migrated **Energy MDM → Multi-HES → Kafka** + **Outage Restoration** (delayed 4h escalation check, zero sleeping state machines) + **AMI Meter Reading → ERP** to plain sync Python handlers verified by unit & real PostgreSQL integration tests.
- **Phase 3:** Implement **TMS Reference Vertical** (`CanonicalVendorDTO`, `CanonicalVendorInvoiceDTO`, `upsert_vendor_to_qb`, `upsert_bill_to_qb`, `export_invoice_docs_to_sftp`) with full out-of-order GEM wakeup & SFTP failure isolation PostgreSQL integration tests.
- **Phase 4 (COMPLETED ✅):** Exposed `GET /api/v1/tenants/{tenant_id}/ip/handlers` and `/{handler_id}` catalog introspection APIs, recursive `condition` (`ConditionGroup` + 12 uppercase `FilterOperator`s) and `target_connection_id` (`409 Conflict` delete guard) on Stitch CRUD, `stitch_routing_decisions` (`MATCHED`/`FILTERED`/`FAILED`) on Trace Detail API, and aligned `@soopa/ip-ui` with Handler catalog picker, Target Connection selector, recursive `ConditionRuleBuilder`, updated `ActiveStitchesTable`, Support Trace Waterfall `Stitch Routing Decisions` panel, and `WAITING_ON_DEPENDENCY`/`SKIPPED` status badges.
