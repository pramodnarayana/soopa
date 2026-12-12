# Gold Standard Data Plane Storage, Sync & Entity Normalization Architecture

**Status:** Approved Target Architecture (Clean V1)  
**Bounded Context:** Integration Platform (`apps/ip`) + Unified Worker (`core/platform/apps/unified-worker`)  
**Supersedes:** Control Plane `ip.sync_runs`, Control Plane runtime sync watermarks on `ip.connection_entities`, and generic L3 JSONB table `public.normalized_records`.  
**Related Blueprints:** [gold_standard_hub_and_spoke_stitch_architecture.md](gold_standard_hub_and_spoke_stitch_architecture.md), [ip_canonical_solutions_and_schema_lifecycle_architecture.md](ip_canonical_solutions_and_schema_lifecycle_architecture.md), [l2_replica_design.md](l2_replica_design.md)

---

## 1. Executive Summary & Architectural Laws

This document defines the **Clean V1 GOLD-standard product and storage architecture** for the Soopa Integration Platform (`apps/ip`) from initial entity discovery and scheduled/manual sync through L1–L3 persistence, Global Entity Map (GEM) identity linking, L4 Stitches, L5 Delivery, and Support Traceability.

### Five Non-Negotiable Product & Architecture Laws

1. **Strict Plane Separation — Data Always Lives in the Data Plane:**
   - **Control Plane (`global_db`, schema `ip`)** stores **configuration and topology only** (`connections`, `connection_entities` config, `connection_policies`, `mapping_specs`, `stitches`, `webhook_endpoints`).
   - **Tenant Data Plane (`ip_shard_*`, schema `public`)** stores **100% of tenant runtime, execution, and business data**: `sync_runs`, `stream_sync_state` (checkpoints/watermarks), `inbound_records`, `replica_records`, predefined entity-specific L3 canonical tables (`mdm_*`, `tms_*`), `global_entity_map`, `outbound_records`, `quarantine_records`, and `ip_trace_events`.
   - Zero cross-plane dual-DB commits during sync execution, and zero Control Plane queries inside Data Plane Trace inspection (`GetIpTraceUseCase`).
2. **Zero Redundant Copies — Every Table Must Earn Its Keep:**
   - **L1 (`inbound_records` + S3):** Ephemeral raw wire audit & replay buffer (short hot TTL of 7–30 days in Postgres; bulk/large payloads offloaded to S3). Not a permanent query store.
   - **L2 (`replica_records`):** Single generic JSONB mirror holding **one row per source record** (latest deduplicated vendor state, overwritten in place). Powers SHA-256 `NOOP` suppression, out-of-order `STALE` protection, full-refresh `TOMBSTONE` detection, API-free L2→L3 backfill, Support RCA, and direct 1-to-1 passthroughs.
   - **L3 (Entity-Specific Canonical Tables Only):** Predefined, strongly-typed domain tables (`mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`, `tms_loads`, `tms_carriers`, etc.) owned by `ip.solutions` with `_custom_attributes JSONB` for occasional tenant-specific extensions.
   - **No `public.normalized_records` Generic JSONB Table:** Eliminated cleanly in V1. Modeled vertical entities write strictly to their typed entity table; unmodeled/1-to-1 generic entities stop cleanly at L2 `replica_records` without creating a redundant JSONB→JSONB copy.
3. **Two Explicit Integration Tiers — No Fake Normalization:**
   - **Tier A — Predefined Canonical Entities (Product Core):** Multi-vendor convergence into entity-specific typed L3 tables + GEM + Stitches.
   - **Tier B — Generic / Unmodeled Entities (1-to-1 Passthrough):** Syncs into L2 `replica_records` and triggers Stitches + `MappingSpec` directly off L2 without pretending a canonical table exists.
4. **First-Class Real-Time & Scheduled Sync (Starting at `30s`):**
   - Pull sync cadences start at `30s` (`manual`, `30s`, `1m`, `5m`, `15m`, `1h`, `6h`, `24h`) and are executed by a real **Due Scheduled Sync Poller** — never passive DB metadata.
   - Pull sync requests (`ip.sync_run.requested`) flow natively through Data Plane `public.ip_outbox` directly into `ip-delivery-worker` (`IP_DELIVERY_DP_EVENT_TYPES`).
5. **Zero-404 End-to-End Traceability & Effortless Sync UX:**
   - Every `SyncRun` records its own Data Plane lifecycle events (`SYNC_RUN_REQUESTED → STARTED → COMPLETED/FAILED/CANCELLED`) into `ip_trace_events`, so clicking any run trace works immediately — even when `PENDING`, `0` records, or `FAILED`.
   - The **Discover Entities & Sync** UI cleanly separates **Sync Run History** (live polling, status, errors, trace, cancel) from **Entity Data** (direct view of L3 canonical rows or L2 replica rows).

---

## 2. Product Mental Model (End-to-End Customer Flow)

Every integration built on our platform follows the exact 5-step operational mental model:

```mermaid
flowchart LR
    subgraph Step1["1. Source Sync (Entity 1)"]
        SRC["Source App (e.g., Landis+Gyr)"]
        S_SYNC["Scheduled (30s+) or Webhook"]
    end

    subgraph Step2["2. Target Baseline (Entity 2)"]
        DST["Target App (e.g., SAP IS-U)"]
        D_SYNC["One-Time Baseline Sync + Webhook"]
    end

    subgraph DataPlane["Tenant Data Plane (100% Runtime & Business Data)"]
        L1["L1 inbound_records (TTL 7-30d + S3)"]
        L2["L2 replica_records (Latest Source State + Diff)"]
        L3["L3 Entity-Specific Tables (mdm_*, tms_*)"]
        GEM["3. Global Entity Map (Source <-> Canonical <-> Target)"]
        STITCH["4. MappingSpec + Active Stitch (L4)"]
        L5["5. Outbound Delivery (L5) + Return-Leg / Webhook"]
    end

    SRC --> S_SYNC --> L1
    DST --> D_SYNC --> L1
    L1 --> L2 --> L3 --> GEM
    L3 --> STITCH --> L5 --> DST
    DST -. "Webhook / Return-Leg keeps L3 & GEM fresh" .-> L1
```

1. **Sync Source Entity (Entity 1):** Configure scheduled pull (`30s`, `1m`, `5m`, …) or real-time webhook. Records flow `L1 → L2 → L3 Entity Table` and automatically register Source identity + `natural_key` in **GEM**.
2. **Sync Target Entity Baseline (Entity 2):** Run a one-time initial pull (`Sync From: All`) to hydrate existing Target records into the **same L3 Entity Table** (or Target domain table) + register Target records in GEM, and configure a Target webhook so updates made by our platform (or directly in Target) stay current in our Data Plane.
3. **Populate & Verify GEM Crosswalk:** Auto-match existing Source ↔ Target records by `natural_key` (or manually link/confirm in GEM) so Solution Developers own crosswalk curation without Platform Developer involvement.
4. **Configure Mapping & Enable Stitch:** Attach a `MappingSpec` and activate the declarative Stitch arrow (`canonical_event_type` + recursive condition + `target_connection_id` + `handler_id`).
5. **Live Data Flow:** Every new/updated Source record normalizes into the L3 Entity Table, resolves its Target ID via GEM (or creates and auto-links on first write), delivers via L5 with connector-routed auth + idempotency, and updates L3/GEM via Target webhook or return-leg callback.

---

## 3. Strict Control Plane vs. Data Plane Ownership

All tenant data belongs strictly in the Tenant Data Plane. Control Plane holds **configuration and topology only**, replicated down to Data Plane workers via `IP_REPLICATION_GRAPH` (Queue-Free HTTPS/SSE Dynamic Watch).

| Table / Entity | Plane | Schema | ID Prefix | Owner / Role | Replicated via SSE? |
|---|---|---|---|---|---|
| `connections` | **Control Plane** | `ip` | `ip_conn_` | External app config (secrets stay in `secret_store`) | Yes (Layer 0) |
| `connection_entities` | **Control Plane** | `ip` | `ip_cent_` | Entity subscription **config only** (`stream_name`, `sync_mode`, `schedule`, `sync_from`, `sync_from_at`, `is_enabled`, `canonical_entity_type`, `primary_key`, `fields_schema`, `cursor_field`) | Yes (Layer 1) |
| `connection_policies` | **Control Plane** | `ip` | `ip_cpol_` | Per-connection RPM limits, concurrency caps, backoff | Yes (Layer 1) |
| `mapping_specs` | **Control Plane** | `ip` | `ip_fmap_` | Declarative field mapping rules | Yes (Layer 0) |
| `stitches` | **Control Plane** | `ip` | `ip_stch_` | Declarative event routing arrows + condition tree | Yes (Layer 1) |
| `webhook_endpoints` / `webhook_event_routes` | **Control Plane** | `ip` | `ip_whk_` / `ip_wrt_` | Inbound webhook ingress config & secret hashes | Yes |
| `outbox` | **Control Plane** | `ip` | `ip_obx_` | Control Plane config/notification events only | No |
| **`stream_sync_state`** *(moved from CP)* | **Data Plane** | `public` | `ip_strm_` | Runtime sync watermarks per `(tenant_id, connection_id, stream_name)`: `cursor_value`, `records_synced_count`, `last_synced_at`, `latest_generation_id` | No |
| **`sync_runs`** *(moved from CP)* | **Data Plane** | `public` | `ip_sync_` | Pull sync execution history, active lock, counters, checkpoints, error state, `trace_id` | No |
| `inbound_records` | **Data Plane** | `public` | `ip_inb_` | L1 ephemeral raw wire audit & replay buffer (TTL 7–30d + S3) | No |
| `replica_records` / `replica_rejections` | **Data Plane** | `public` | `ip_rep_` / `ip_rej_` | L2 latest deduplicated source-format JSONB mirror + extraction rejections | No |
| **Entity-Specific L3 Tables** (`mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`, `tms_loads`, `tms_carriers`, …) | **Data Plane** | `public` | `ip_nrm_` | **L3 Canonical Business Layer** — strongly-typed columns + `_custom_attributes JSONB` | No |
| `global_entity_map` | **Data Plane** | `public` | `ip_gem_` | Cross-system identity crosswalk (`source ↔ canonical_id ↔ dest`, `natural_key`, `match_status`) | No |
| `normalization_ledger` / `normalization_rejections` / `pending_references` | **Data Plane** | `public` | `ip_nlg_` / `ip_nrj_` / `ip_pref_` | L3 idempotency ledger, quality rejections, late-arriving FK resolution | No |
| `outbound_records` / `quarantine_records` | **Data Plane** | `public` | `ip_out_` / `ip_qrn_` | L5 delivery audit ledger and terminal DLQ | No |
| `ip_trace_events` / `ip_stitch_routing_decisions` / `ip_replay_ledger` | **Data Plane** | `public` | `ip_trace_evt_` / `ip_srd_` | Complete end-to-end trace waterfall (including `SYNC_RUN_*` events), stitch audit, replay audit | No |
| `ip_batch_manifests` | **Data Plane** | `public` | `ip_ibatch_` | Gear 2 high-frequency telemetry macro-batch reconciliation (S3/Parquet bypass) | No |
| `ip_outbox` / `ip_processed_events` | **Data Plane** | `public` | `ip_dp_obx_` | Data Plane transactional outbox (`SyncRunRequested`, `InboundRecordCreated`, `OutboundRecordCreated`, …) & consumer idempotency | No |

> [!IMPORTANT]
> **Eliminated Cross-Plane Writes:** Previously, `RunSyncUseCase._persist_page()` wrote `inbound_records` to the Tenant Data Plane and then opened a second transaction to the Global Control Plane to update `ip.sync_runs` and `ip.connection_entities.cursor_value`. Moving `sync_runs` and `stream_sync_state` into the Tenant Data Plane allows each pulled page (`inbound_records` + `sync_runs` + `stream_sync_state` + `ip_outbox`) to commit in **one single ACID Data Plane transaction**.

---

## 4. The 3-Layer Data Plane Storage Model (Zero Redundant Copies)

Every storage table in the Data Plane must pass one strict test: **"Does this copy provide an irreplaceable capability that no other layer can provide?"**

### 4.1 Layer-by-Layer Justification & Retention

| Layer | Table(s) | Storage Shape | Retention | Irreplaceable Capabilities |
|---|---|---|---|---|
| **L1 — Wire Audit** | `inbound_records` (+ S3 for `>= 64 KB` / bulk pages) | Append-only raw HTTP/webhook bytes | **Ephemeral TTL (7–30 days hot in Postgres)**; auto-purged by `ip-dp-jobs-worker` | Forensic Support RCA ("exact raw payload vendor sent at 14:02"), SHA-256 tamper proof, raw emergency replay. **Not** a permanent copy. |
| **L2 — Source Replica** | `replica_records` | **1 generic JSONB table** (latest vendor schema, 1 row per source record, updated in place) | Live mirror of source entity | 1. **SHA-256 `NOOP` suppression** on 30s/1m pull syncs (unchanged rows stop at L2, never re-firing L3/L4/L5).<br>2. **Out-of-order `STALE` protection** via cursor comparison.<br>3. **Full-refresh `TOMBSTONE` detection** via `last_seen_generation`.<br>4. **API-free L2→L3 backfill** when fixing a normalizer bug or adding a newly mapped column (zero vendor API calls).<br>5. **Direct data store for Tier B (1-to-1 / unmodeled) connectors**.<br>6. **Vendor vs. platform RCA** side-by-side comparison. |
| **L3 — Canonical Entity Tables** | `mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`, `tms_loads`, `tms_carriers`, … | **Predefined strongly-typed SQL tables** + `_custom_attributes JSONB` | Permanent business retention (partitioned where time-series) | 1. **Multi-vendor convergence** (Landis+Gyr + Itron + SAP IS-U → one unified schema).<br>2. **Real SQL types, constraints, composite indexes, aggregations (`SUM(kwh_delivered)`), and time-range partitioning**.<br>3. **Strongly-typed DTO contracts** for Solution handlers and GEM.<br>4. **Zero runtime DDL** (pre-verified versioned solution migrations). |

> [!NOTE]
> **High-Volume Telemetry Bypass (Gear 2):** For 10M+ interval-read workloads, Gear 2 (`ProcessIntervalBatchUseCase` + `ip_batch_manifests`) streams directly through S3/Parquet into partitioned L3/analytics stores and bypasses row-by-row `inbound_records` and `replica_records` in Postgres.

### 4.2 Clean V1 Removal of `public.normalized_records`

`public.normalized_records` (generic L3 JSONB table) is **removed completely** in Clean V1:

- **Why it is removed:**
  1. For every modeled vertical entity (Energy, TMS, ERP), `public.normalized_records` was **already unused** — writers wrote exclusively to entity-specific typed tables (`mdm_*`, `tms_*`).
  2. For unmodeled / generic HTTP streams, copying JSONB from `replica_records` into `normalized_records` created a **redundant JSONB → JSONB duplicate** with zero type safety, zero SQL indexing value, and zero multi-vendor convergence.
  3. Maintaining two L3 storage paradigms (`mdm_*` typed tables + `normalized_records` JSONB) created dual-architecture confusion across the repository layer, UI, and team.

- **Exact Clean V1 Replacement Semantics:**

```mermaid
flowchart TD
    L1["L1: inbound_records (TTL 7-30d + S3)"] --> L2["L2: replica_records (1 row/source entity, SHA-256 diff)"]
    L2 -->|"Mutated (INSERT / UPDATE / TOMBSTONE)"| CHECK{"Has registered CanonicalWriterPort\nfor entity's canonical_type?"}

    CHECK -->|"Yes — Tier A (Canonical Entity)"| L3["L3: Entity-Specific Typed Table\n(mdm_meter_readings, mdm_service_points,\nmdm_billing_readings, tms_loads, ...)"]
    L3 --> GEM_A["Auto-register Source + natural_key in GEM"]
    GEM_A --> EVT_A["Emit Canonical Event\n(ip.canonical_record.changed)"]
    EVT_A --> STITCH["L4 Stitch + MappingSpec -> L5 Delivery"]

    CHECK -->|"No — Tier B (Unmodeled / 1-to-1 Entity)"| STOP_L2["Stop at L2 replica_records\n(Zero redundant JSONB copy)"]
    STOP_L2 --> GEM_B["Optional GEM Source registration\n(entity_domain = stream_name)"]
    GEM_B --> EVT_B["Emit Replica Event\n(ip.replica_record.changed)"]
    EVT_B --> STITCH
```

- **Ports & Engine Purity (`ip.engine` stays 100% vertical-agnostic):**
  - `ip.engine` interacts with L3 strictly through `CanonicalWriterRegistryPort` and `CanonicalReaderRegistryPort` (IoC Ports implemented by `ip.solutions`).
  - `SqlAlchemyNormalizedRecordRepository` operates strictly as a pure **`CanonicalReaderRegistryPort` facade** dispatching reads to registered entity-specific `CanonicalReaderPort` implementations (no fallback table query against `public.normalized_records`).
  - For Tier B entities (no registered `CanonicalWriterPort`), `ProcessInboundRangeUseCase` completes cleanly at L2 `replica_records`, emits `ip.replica_record.changed` for 1-to-1 Stitches, and the dedicated **Entity Detail Page → Data** tab reads directly from `replica_records`.
  - Pure `ip.engine` unit tests register a test fake `CanonicalWriterPort` / `CanonicalReaderPort` in `tests/` — never relying on a production junk-drawer table.

---

## 5. Data Plane Sync Engine, Scheduling (`30s`+) & Zero-404 Traceability

### 5.1 End-to-End Pull Sync Sequence (100% Data Plane Runtime)

```mermaid
sequenceDiagram
    autonumber
    actor Trigger as UI "Sync" Button / DueScheduledSyncPoller
    participant API as TriggerSyncRunUseCase
    participant CP as Control Plane (Config Read Only)
    participant DP as Tenant Data Plane (public.*)
    participant DEL as ip-delivery-worker
    participant EXT as External App (Landis+Gyr / SAP)
    participant ORC as ip-orchestrator-worker

    Trigger->>API: TriggerSyncRunCommand(tenant_id, connection_id, stream)
    API->>CP: Read immutable config (Connection + ConnectionEntity)
    API->>DP: BEGIN TX
    API->>DP: Guard active SyncRun (uq_ip_sync_runs_active_stream)
    API->>DP: Read stream_sync_state (cursor_value, latest_generation_id)
    API->>DP: INSERT sync_runs (PENDING, trace_id=ip_trc_...)
    API->>DP: INSERT ip_trace_events (ip.sync_run.requested)
    API->>DP: INSERT ip_outbox (ip.sync_run.requested)
    API->>DP: COMMIT TX
    API-->>Trigger: 202 SyncRunSummaryDTO (run_id, status=PENDING, trace_id)

    Note over DP,DEL: Direct Data Plane Outbox Drain (Zero CP Outbox Dependency)
    DEL->>DP: Claim ip.sync_run.requested from public.ip_outbox
    DEL->>DP: Transition sync_runs -> RUNNING + INSERT ip_trace_events (ip.sync_run.started)
    DEL->>EXT: connector.read_stream(cursor, limit)

    loop Each Pulled Page (Single Atomic DP Transaction)
        EXT-->>DEL: RecordEnvelopeDTO page
        DEL->>DP: BEGIN TX
        DEL->>DP: INSERT inbound_records (trace_id=sync_run.trace_id)
        DEL->>DP: UPDATE sync_runs (pages++, records++, bytes++, end_checkpoint)
        DEL->>DP: UPSERT stream_sync_state (cursor_value, records_synced_count, last_synced_at)
        DEL->>DP: INSERT ip_outbox (ip.inbound_record.created)
        DEL->>DP: COMMIT TX
    end

    DEL->>DP: Transition sync_runs -> SUCCEEDED (or FAILED + error_code/message)
    DEL->>DP: INSERT ip_trace_events (ip.sync_run.completed / failed)

    Note over DP,ORC: Fused L2 + L3 + GEM + L4 inside Tenant Data Plane
    ORC->>DP: Claim ip.inbound_record.created from public.ip_outbox
    ORC->>DP: ProcessInboundRangeUseCase: L2 replica_records -> L3 Entity Table -> GEM -> L4 Stitch
```

### 5.2 Outbox & Worker Topology Fixes

1. **Data Plane Direct Sync Dispatch (`IP_DELIVERY_DP_EVENT_TYPES`):**
   - Add `IpEventType.SYNC_RUN_REQUESTED.value` to `IP_DELIVERY_DP_EVENT_TYPES` in `publisher_factory.py` and route `(IpEventType.SYNC_RUN_REQUESTED, REALTIME|BULK)` in `build_ip_dp_outbox_router(...)`.
   - `IpDeliveryWorkerModule` already consumes `IP_DELIVERY_DP_EVENT_TYPES` directly from tenant shard `public.ip_outbox` — so pull sync execution has **zero dependency on Control Plane `ip.outbox`**.
2. **Local Dev Worker Parity (`unified-worker`):**
   - Update `core/platform/apps/unified-worker/src/unified_worker/main.py` so `ENABLED_APPS=ip` starts all four IP workers: `["ip-orchestrator-worker", "ip-delivery-worker", "ip-dp-jobs-worker", "ip-cp-jobs-worker"]` (and similarly include `edi-cp-jobs-worker` for `ENABLED_APPS=edi`).

### 5.3 Scheduled Pull Sync Engine (`30s` Minimum Cadence)

#### Supported `EntitySyncSchedule` Values

| Enum Member | Wire Value | UI Label | Interval Seconds |
|---|---|---|---|
| `MANUAL` | `"manual"` | Manual only | `None` (never auto-scheduled) |
| `EVERY_30S` | `"30s"` | Every 30 seconds | `30` |
| `EVERY_1M` | `"1m"` | Every 1 minute | `60` |
| `EVERY_5M` | `"5m"` | Every 5 minutes | `300` |
| `EVERY_15M` | `"15m"` | Every 15 minutes | `900` |
| `HOURLY` | `"1h"` | Hourly | `3600` |
| `EVERY_6H` | `"6h"` | Every 6 hours | `21600` |
| `DAILY` | `"24h"` | Daily | `86400` |

#### `DueScheduledSyncPoller` Architecture (Runs Inside `ip-dp-jobs-worker`)

- **Tick Interval:** Configurable `ip_scheduled_sync_poll_interval_sec` (default **`10s`** so `30s` schedules fire accurately within ≤10s jitter).
- **Execution Algorithm (Per Tenant Shard, Concurrency-Safe):**
  1. Read enabled scheduled `ConnectionEntity` configs (`is_enabled = True`, `schedule != 'manual'`) from Control Plane config catalog / replicated `IpRuntimeConfigRegistryPort` (config read only — zero writes to Control Plane).
  2. For each tenant shard, query Data Plane `stream_sync_state` + active `sync_runs` (`status IN ('PENDING', 'RUNNING')`) in one batched query.
  3. An entity is **due** if and only if:
     - No active `PENDING` or `RUNNING` `SyncRun` exists for `(tenant_id, connection_id, stream_name)`, AND
     - `last_synced_at is None` (never synced yet) **OR** `now - last_synced_at >= schedule_interval_seconds`, AND
     - Respects exponential cooldown after consecutive terminal failures (e.g., `AUTH_EXPIRED` does not hammer the vendor every 30s; surfaces actionable error in UI).
  4. For each due entity, invoke `TriggerSyncRunUseCase` (which writes `SyncRun(PENDING)` + `ip_trace_events` + `ip_outbox` atomically in the Tenant Data Plane).
  5. Multi-replica safety is guaranteed structurally by the Data Plane partial unique index `uq_ip_sync_runs_active_stream` — two concurrent pollers can never enqueue duplicate active runs for the same `(tenant_id, connection_id, stream)`.

### 5.4 Stuck-Run Recovery & User Cancel

- **Explicit Cancel (`POST /api/v1/tenants/{tenant_id}/ip/connections/{connection_id}/sync-runs/{run_id}/cancel`):**
  - `CancelSyncRunUseCase` transitions any `PENDING` or `RUNNING` `SyncRun` in the Tenant Data Plane to `CANCELLED`, records `ip.sync_run.cancelled` in `ip_trace_events`, and immediately frees the partial unique active-run lock so the user is never permanently blocked.
- **Automatic Stale-Run Watchdog (Inside `ip-dp-jobs-worker`):**
  - Any `PENDING` run older than `sync_run_pending_timeout_sec` (e.g., `300s`) or `RUNNING` run whose `updated_at` heartbeat is older than `sync_run_stale_timeout_sec` (e.g., `900s`) is automatically transitioned to `FAILED` (`error_code="SYNC_RUN_TIMED_OUT"`) with a Data Plane `ip_trace_events` entry so a crashed worker never deadlocks an entity.

### 5.5 Zero-404 Data Plane Traceability

- `SyncRun` emits trace events into Data Plane `ip_trace_events` on every state transition:
  - `ip.sync_run.requested` (on `PENDING` creation)
  - `ip.sync_run.started` (on `RUNNING` transition)
  - `ip.sync_run.completed` (on `SUCCEEDED`, with `pages_synced`, `records_synced`, `bytes_synced`, `end_checkpoint`)
  - `ip.sync_run.failed` (on `FAILED`, with `error_code`, `error_message`)
  - `ip.sync_run.cancelled` (on `CANCELLED`, with `actor`, `reason`)
- `GetIpTraceUseCase` remains **100% Data Plane** (zero Control Plane queries) and also loads any matching `sync_runs` row for `trace_id` from the Tenant Data Plane.
- **Result:** Clicking any Sync Run trace — whether `PENDING`, `RUNNING`, `SUCCEEDED` with `0` records, `FAILED`, or `CANCELLED` — **always** renders a complete trace waterfall and **never** throws `404 Trace '...' was not found`.

---

## 6. Clean V1 Database Schema & Migration Contracts

Per our Single Development Migration File policy, all changes are amended in place in the two initial migration files (`0001_initial_global_schema.py` and `0001_engine_core_schema.py`).

### 6.1 Control Plane (`global_db`, schema `ip`) — Config Only

1. **Remove `ip.sync_runs`** completely from `control_plane.py` and `0001_initial_global_schema.py`.
2. **Trim runtime watermark columns from `ip.connection_entities`** (`cursor_value`, `records_synced_count`, `last_synced_at` move to Data Plane `public.stream_sync_state`). `ip.connection_entities` retains strictly configuration columns:
   - `id`, `tenant_id`, `connection_id`, `stream_name`, `sync_mode`, `schedule`, `sync_from`, `sync_from_at`, `is_enabled`, `canonical_entity_type`, `primary_key`, `fields_schema`, `cursor_field`, `created_at`, `updated_at`.
   - `schedule` (`VARCHAR(32)`) supports `manual`, `30s`, `1m`, `5m`, `15m`, `1h`, `6h`, `24h`.

### 6.2 Tenant Data Plane (`ip_shard_*`, schema `public`) — 100% Runtime & Business Data

1. **Add `public.sync_runs`** (with RLS on `tenant_id`):
   - Primary Key: `id VARCHAR(64)` (`ip_sync_*`)
   - Columns: `tenant_id VARCHAR(128) NOT NULL`, `connection_id VARCHAR(64) NOT NULL`, `stream VARCHAR(128) NOT NULL`, `kind VARCHAR(32) NOT NULL`, `generation_id INTEGER NOT NULL DEFAULT 1`, `status VARCHAR(32) NOT NULL DEFAULT 'PENDING'`, `start_checkpoint TEXT`, `end_checkpoint TEXT`, `pages_synced INTEGER NOT NULL DEFAULT 0`, `records_synced BIGINT NOT NULL DEFAULT 0`, `bytes_synced BIGINT NOT NULL DEFAULT 0`, `retries_count INTEGER NOT NULL DEFAULT 0`, `error_code VARCHAR(64)`, `error_message TEXT`, `trace_id VARCHAR(64) NOT NULL`, `correlation_id VARCHAR(255)`, `started_at TIMESTAMPTZ`, `finished_at TIMESTAMPTZ`, `updated_at TIMESTAMPTZ NOT NULL`, `created_at TIMESTAMPTZ NOT NULL`.
   - Indexes:
     - `uq_ip_sync_runs_active_stream`: `UNIQUE (tenant_id, connection_id, stream) WHERE status IN ('PENDING', 'RUNNING')`
     - `idx_ip_sync_runs_tenant_conn_created`: `(tenant_id, connection_id, created_at DESC)`
     - `idx_ip_sync_runs_trace`: `(tenant_id, trace_id)`
     - `idx_ip_sync_runs_status_updated`: `(tenant_id, status, updated_at)`
2. **Add `public.stream_sync_state`** (with RLS on `tenant_id`):
   - Primary Key: `id VARCHAR(64)` (`ip_strm_*`)
   - Unique Constraint: `uq_ip_stream_sync_state_stream (tenant_id, connection_id, stream_name)`
   - Columns: `tenant_id VARCHAR(128) NOT NULL`, `connection_id VARCHAR(64) NOT NULL`, `stream_name VARCHAR(128) NOT NULL`, `cursor_value TEXT`, `records_synced_count BIGINT NOT NULL DEFAULT 0`, `latest_generation_id INTEGER NOT NULL DEFAULT 0`, `last_synced_at TIMESTAMPTZ`, `consecutive_failures INTEGER NOT NULL DEFAULT 0`, `last_error_code VARCHAR(64)`, `last_error_message TEXT`, `updated_at TIMESTAMPTZ NOT NULL`.
   - Note: `ListConnectionEntitiesUseCase` joins/hydrates Control Plane `ConnectionEntity` config with Tenant Data Plane `stream_sync_state` in the Application Layer so the UI receives both config (`schedule`, `sync_from`) and live runtime metrics (`records_synced_count`, `last_synced_at`, `cursor_value`) cleanly without polluting Control Plane DB.
3. **Drop `public.normalized_records`** from `data_plane.py` and `0001_engine_core_schema.py`.
   - Predefined entity-specific L3 canonical tables (`mdm_meter_readings`, `mdm_service_points`, `mdm_billing_readings`, `tms_loads`, `tms_carriers`, and future vertical tables) are the **sole** L3 tables.
   - Ensure all entity-specific L3 tables carry `_custom_attributes JSONB NOT NULL DEFAULT '{}'::jsonb` for tenant-specific extensions.

---

## 7. Discover Entities & Sync UX Specification

The **Discover Entities & Sync** tab (`ConnectionEntitiesSyncTab.tsx`) must make testing and operating syncs completely effortless and self-explanatory.

### 7.1 Entity Table (Top Section — Subscribed Entities & Data)

Each discovered & enabled entity row shows:

| Column | Display & Behavior |
|---|---|
| **Entity & Tier Badge** | Stream name (e.g., `meter_readings`) + explicit Tier badge:<br>• **Canonical → `MDM Meter Readings`** (Tier A, writes to typed L3 table + GEM)<br>• **Replica Only (1-to-1)** (Tier B, writes to L2 `replica_records`, ready for direct Stitch) |
| **Sync From** | `All`, `Last 24h`, `Last 7d`, `Last 30d`, `Last 90d`, `Custom` |
| **Schedule** | `Manual`, **`Every 30 seconds`**, **`Every 1 minute`**, `Every 5 minutes`, `Every 15 minutes`, `Hourly`, `Every 6 hours`, `Daily` |
| **Synced Records & Last Sync** | Live count from Data Plane `stream_sync_state.records_synced_count` + relative `last_synced_at` + next scheduled run indicator (when schedule ≠ `manual`) |
| **Actions** | • **Sync Now** (disables only while an active run is in flight for that entity, shows live spinner)<br>• **View Data (`N`)** — primary, unmistakable button expanding/opening the entity's actual synced records (reads from entity-specific L3 table for Tier A, or L2 `replica_records` for Tier B, with live refresh after sync completes)<br>• **Reset Cursor** (for clean re-sync testing) |

### 7.2 Sync Run History (Bottom Section — Clearly Distinct From Data)

- Explicitly titled **Sync Run History (Execution Log)** with subtitle *"Tracks pull sync jobs — synced records appear under **View Data** on each entity above."*
- **Live Auto-Polling:** Automatically polls every `2s` whenever any run is `PENDING` or `RUNNING`, and automatically invalidates/refreshes the Entity table and Entity Data view the instant a run transitions to `SUCCEEDED` or `FAILED`.
- **Columns:** `Run ID`, `Entity`, `Kind` (`INITIAL` / `INCREMENTAL` / `FULL_REFRESH`), `Status` badge (`PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`), `Records Pulled`, `Duration`, `Error` (inline truncated message + tooltip when `FAILED`), and `Actions`:
  - **Open Trace** (opens Data Plane Trace Inspector — guaranteed never `404`).
  - **Cancel** (shown on `PENDING` / `RUNNING` rows to immediately release stuck runs).

### 7.3 Simulator Canonical Entity Preset Catalog (`SimulatorEntityFormView.tsx`)

To eliminate manual typo errors and guesswork when simulating source or target apps in `universal_simulator`, Simulator Entity creation exposes a **backend-driven, searchable Canonical Entity Preset combobox**:

- **Backend Endpoint:** `GET /api/v1/tenants/{tenant_id}/ip/simulator/canonical-presets`
  - Dynamically assembled from the registered `CanonicalEntityRegistry` / `StreamNormalizerRegistry` + Solution domain catalog (zero hardcoded entity lists in the frontend).
  - Returns for each predefined entity: `canonical_type` (`MDM_METER_READING`, `MDM_SERVICE_POINT`, `MDM_BILLING_READING`, `TMS_LOAD`, `TMS_CARRIER`, …), `display_name`, `domain` (`energy`, `tms`), `table_name` (`mdm_meter_readings`, `mdm_billing_readings`, …), `stream_name` (`meter_readings`, `billing_readings`, …), `primary_key`, `cursor_field`, and a realistic `sample_payload` matching the normalizer's expected source contract.
- **UI Behavior:**
  - Searchable combobox **"Target Normalized Entity"** listing all predefined normalized entities plus **"Custom / Replica-Only (Tier B)"**.
  - Selecting any predefined entity auto-fills `entity_name`, `primary_key`, and the editable Monaco JSON blueprint, and displays a clear badge: `Writes to: mdm_meter_readings` (or `mdm_billing_readings`, etc.).
  - Testers can still edit the JSON payload or pick "Custom / Replica-Only (Tier B)" to simulate arbitrary unmodeled streams.

---

## 8. Clean V1 Implementation Roadmap & Verification Plan

| Phase | Scope | Key Files & Deliverables |
|---|---|---|
| **Phase 1 — Data Plane Sync Runs & Watermarks** | Move `sync_runs` and `stream_sync_state` to Tenant Data Plane; route `SYNC_RUN_REQUESTED` through Data Plane `public.ip_outbox`; record `SYNC_RUN_*` events in Data Plane `ip_trace_events`; include `ip-cp-jobs-worker` in `unified-worker/main.py`; add `CancelSyncRunUseCase` + stale-run watchdog. | `data_plane.py`, `control_plane.py`, `0001_initial_global_schema.py`, `0001_engine_core_schema.py`, `sync_run_repository.py`, `stream_sync_state_repository.py`, `sync_run_use_cases.py`, `run_sync_use_case.py`, `get_ip_trace_use_case.py`, `publisher_factory.py`, `unified_worker/main.py` |
| **Phase 2 — `30s` / `1m` Schedules & Real Poller** | Add `EVERY_30S` (`30s`) and `EVERY_1M` (`1m`) to `EntitySyncSchedule` (backend + UI); implement `DueScheduledSyncPoller` inside `ip-dp-jobs-worker` with failure backoff and active-run guard. | `replication/enums.py`, `due_scheduled_sync_poller.py`, `ip_dp_jobs_worker.py`, `apps/ip/packages/ui/src/domain/enums.ts` |
| **Phase 3 — Remove `public.normalized_records` (Clean V1)** | Drop `public.normalized_records` table, ORM model, and generic fallback branch in `NormalizeReplicaRecordUseCase`; route Tier A strictly through `CanonicalWriterPort` / `CanonicalReaderPort` and Tier B cleanly through L2 `replica_records`; update engine tests with fake `CanonicalWriterPort`/`CanonicalReaderPort`. | `data_plane.py`, `0001_engine_core_schema.py`, `normalize_replica_record_use_case.py`, `process_inbound_range_use_case.py`, `normalized_record_repository.py` |
| **Phase 4 — Simulator Canonical Entity Preset Catalog** | Expose `GET /simulator/canonical-presets` dynamically from Solution registries and add searchable "Target Normalized Entity" combobox in `SimulatorEntityFormView.tsx` with auto-fill of `entity_name`, `primary_key`, target table badge, and sample JSON blueprint. | `sandbox/universal/router.py`, `sandbox/universal/presets.py`, `SimulatorEntityFormView.tsx`, `use-simulator-queries.ts` |
| **Phase 5 — Discover Entities & Sync UI Overhaul** | Add Tier A/B badge, `30s`/`1m` schedule options, unmistakable **View Data (`N`)** action (supporting both L3 canonical tables and Tier B L2 `replica_records`), live `2s` polling while runs are active, inline error surface, and **Stop** button on active runs. | `ConnectionEntitiesTable.tsx`, `connection-entities-columns.tsx`, `IpConnectionEntityDetailPage.tsx`, `ConnectionEntitiesSyncTab.tsx`, `NormalizedEntityDataTable.tsx`, `useConnectionEntitiesSyncController.ts` |
| **Phase 6 — Verification & Quality Gates** | Re-run dev migrations (global + tenant), verify `ruff`, `mypy`, `tach check`, `pytest` (including Narrow Integration Tests with nested `SAVEPOINT` rollbacks), `oxlint`, `tsc --noEmit`, `vitest run`, and end-to-end live test of **Landis+Gyr (`30s` sync) → `mdm_meter_readings` + GEM → Stitch → SAP IS-U (`mdm_billing_readings`)**. | Full Python & TypeScript CI gates + live E2E verification |
