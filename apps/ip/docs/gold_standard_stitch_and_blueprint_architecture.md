# Gold Standard Stitch & Blueprint Architecture

**Status:** Living Architecture Specification (Revision 3 — Phases 1–4 Implemented & Verified; Phase 5 Two-Primitive Evolution Approved)  
**Scope:** Integration Platform (`apps/ip/packages/ip`, `apps/ip/packages/ui`, `core/platform/packages/orchestration`, `core/ucp/apps/dashboard`)  
**Policy:** Clean V1 — zero legacy facades, zero dual paths, single development migration per database (`global` + `tenant`) amended in place. Every section distinguishes **Implemented (Phases 1–4)** from **Planned Evolution (Phase 5–6)** so documentation remains 100% consistent with live code.

---

## 1. Executive Summary & Architectural North Star

### 1.1 Product Identity
Soopa Integration Platform (IP) is a **Hub-Centric Programmable Integration Platform**:

1. **Foundation (The Hard 80% — Platform-Owned):**
   - Multi-tenant **Connections** (OAuth2 token refresh, SFTP, Kafka, Webhooks, Secrets, Egress Policy)
   - **Dual-Gear Hub**
     - **Gear 1 (`TRANSACTIONAL`):** Row-level L1 Raw Inbound → L2 Deduplicated Replicas → L3 Canonical Entities & GEM Identity Crosswalk → L5 Audited Outbound Delivery
     - **Gear 2 (`BATCH_COLUMNAR`):** High-volume S3/Arrow/DuckDB L0/L1 Shock-Absorber (`BufferRawIntervalBatchUseCase`) → `BatchManifest` zero-loss reconciliation → Vectorized L2/L3 normalization (`ProcessIntervalBatchUseCase`) → S3-persisted Claim-Check URI delivery
   - **Observability & Support Cockpit:** End-to-end Trace Waterfall, Lineage, and 1-click **Replay / Modify & Replay**
2. **Two-Primitive Programmable Layer (The Unique 20% — Zero-Boilerplate Developer Experience):**
   - **Primitive 1 — Declarative Entity Sync (~80% of flows):** Attached directly to normalized Hub Entities or Replica streams (`platform.entity_destination_sync` + `MappingSpec` with declarative GEM crosswalks, automatic `WaitForGem` parking, and Phase 5 replica/table lookups). Scales to 100,000+ tenant flows using **1 platform Blueprint** — never 10,000 Blueprint cards.
   - **Primitive 2 — Custom Code Flows (~20% of flows):** Plain Python domain functions (vertical Solutions in Git today; tenant-scoped `CustomFunction` executed inside isolated **AWS Lambda** Firecracker microVMs in Phase 5).
   - **Hard Security Invariant:** Shared `unified-worker` processes **never** run `exec()` / `eval()` on untrusted DB-stored Python. Custom tenant code runs strictly in ephemeral isolated sandboxes with zero DB/KMS secrets and calls back to Soopa via short-lived, single-tenant, capability-scoped tokens.
   - **Plain-Function Rule (Phase 5):** Solution developers write pure domain functions (`sync_vendor_to_qb(vendor, qb)`) — never accepting raw `event: dict`, `HandlerPorts`, or manual `WaitForGem` boilerplate. The platform engine pre-resolves typed payloads, GEM dependencies (auto-parking when missing), replica lookups, and scoped connection clients before invocation.
3. **Tenant Activation Layer (Control Plane — Operator-Owned in UI & DB):**
   - **Stitches:** A tenant's declarative activation (`DRAFT` / `ACTIVE` / `PAUSED`) of a `PUBLIC` Blueprint, stored in PostgreSQL and replicated to Data Planes via Queue-Free Config Sync (`REPLICATION_GRAPH`, `include_shared=False`).
   - Answers the 5 runtime questions shared Python code cannot know at deploy time:
     1. *Lifecycle state (`DRAFT`, `ACTIVE`, `PAUSED`) for Tenant X*
     2. *Concrete bound Connections per Blueprint slot (e.g., Prod vs. Sandbox, 1 MDM + N HES + pickup channels)*
     3. *Tenant business routing filters (`ConditionGroup`)*
     4. *Tenant-specific field mapping overrides (`MappingSpec`)*
     5. *Operational health, routing audit (`ip_stitch_routing_decisions`), and Replay scope*

### 1.2 Locked Architectural & Clean V1 Decisions

| Area | Gold Standard Contract |
|---|---|
| **Code vs. Database Boundary** | Core engine & vertical Blueprints live in **Git (Python)**. Tenant activations (`Stitches`), connection bindings, filter rules, field mappings, and typed config live in **PostgreSQL (declarative)**. In **Phase 5**, tenant-scoped custom functions store immutable versioned metadata (`v1`, `v2`, `sha256`, Lambda ARN) in PostgreSQL + `config_sync`, while executing strictly inside isolated **AWS Lambda** sandboxes (never in-process `exec()`). |
| **No New SDK Package** | Evolve existing [handler_ports.py](../packages/ip/src/ip/engine/ports/outbound/handler_ports.py) (`HandlerPorts`, `IpHandlerRegistrarPort`, new `BlueprintRegistryPort`). Never introduce a wrapper SDK for in-monorepo workflows. |
| **Zero Legacy Dual-Paths** | **Delete** `PLATFORM_TENANT_ID` shared stitches (`build_default_stitches`, `build_energy_stitches`, `build_tms_stitches`), `handlers_router.py` (`/ip/handlers`), `/ip/stitches/definitions` list catalog, `BUILT_IN_MAPPED_DELIVERY_HANDLER_ID` (`ip.deliver_mapped_record`), `IP_MAPPING_SPEC_ID_PAYLOAD_KEY`, `Stitch.target_connection_id`, `Stitch.linked_stitch_id`, `Stitch.is_trigger`, `Stitch.correlation_key_field`, client-supplied `stitch_id`, and Control Plane `InMemoryStitchCatalogRegistry` split-brain. |
| **Canonical Ubiquitous Language** | Standardize on **`blueprint_id`** across Domain, DB, Config Sync, API, and UI (retiring `target_workflow_id` / `workflowId` on Stitch aggregates and DTOs). |
| **Use Case #1 (Gear 1 Sync)** | Built-in generic **`platform.entity_destination_sync`** Blueprint (`HUB_ENTITY_PICKER`, supporting both Canonical Entities and Replica-Only Streams with zero custom Python) **plus** domain Gear 1 Blueprints (`energy.sync_meter_reading_erp`, `tms.load_tender_erp_sync`, `energy.handle_outage_detected`). |
| **Use Case #2 (Gear 2 MDM ↔ Multi-HES)** | Unified `PUBLIC` Gear 2 Blueprint **`energy.mdm_hes_extract`** declaring multi-event routes (`command.mdm.hes_extract` → fan-out; `ip.interval_batch.processed` → stream normalized S3 batch back to bound `mdm` immediately on arrival) and multi-connection slots (`mdm`, `hes_sources[]`, `pickup_channels[]`). |
| **Zero-Jargon Stitch UI** | **100% hidden from UI:** raw handler IDs, `INTERNAL` child handlers (`dispatch_hes_slice`, `check_outage_escalation`, `deliver_gear2_batch_to_mdm`), `L3 Canonical Event Type`, `Idempotency Key Field`, and `Concurrency Key Field`. Replace `"Initial Pipeline State"` with **`Save as Draft`** (`DRAFT`) / **`Create & Activate`** (`ACTIVE`). |
| **In-Place Editing & Detail Route** | Operators edit Name, Description, Connection Bindings, Source Entity (for `HUB_ENTITY_PICKER`), Field Mapping, Filter Rules, Config, and `ACTIVE`/`PAUSED` status in place (`blueprint_id` is immutable → `422 BLUEPRINT_IMMUTABLE`). Detail page routes by **`$stitchId`** (`/tenant/ip/stitches/$stitchId`), never `$workflowId`. |

---

## 2. System Topology, Entity Relationships & Execution Flows

### 2.1 Control Plane ↔ Data Plane Topology

```mermaid
flowchart LR
    subgraph Git["Developer Code (Git — Plain Python)"]
        BP1["Built-in Blueprint<br/>platform.entity_destination_sync<br/>(Gear 1)"]
        BP2["Domain Blueprint<br/>energy.sync_meter_reading_erp<br/>(Gear 1)"]
        BP3["Domain Blueprint<br/>energy.mdm_hes_extract<br/>(Gear 2, Multi-Event Routes)"]
        CHILD["Child Handlers<br/>visibility=INTERNAL<br/>(Hidden from UI)"]
    end

    subgraph CP["Global Control Plane (ip schema, PostgreSQL)"]
        REG["BlueprintRegistryPort<br/>(PUBLIC Manifests Only)"]
        ST["ip.stitches<br/>(Aggregate Root + status/config)"]
        BND["ip.stitch_connection_bindings<br/>(Aggregate Child Table<br/>Composite FK RESTRICT)"]
        MAP["ip.mapping_specs"]
        ENT["ip.connection_entities"]
        CL["config_sync.config_changelog<br/>(MVCC txid + version)"]
    end

    subgraph UI["Soopa IP UI (@soopa/ip-ui)"]
        CAT["1. Pick Blueprint<br/>(GET /ip/blueprints)"]
        FORM["2. Bind Connections, Hub Entity,<br/>Mapping, Filters & Config"]
        ACT["3. Save as Draft /<br/>Create & Activate"]
    end

    subgraph DP["Tenant Data Plane Shard (PostgreSQL + Workers)"]
        SYNC["Config Sync Watch (SSE)<br/>Local StitchCatalogRegistry"]
        G1["Gear 1 Router<br/>(Canonical + Replica-Only -> Orchestrator)"]
        G2["Gear 2 Router<br/>(ip.interval_batch.processed -> Orchestrator)"]
        RUN["workflow_runs<br/>(context_metadata JSONB)"]
        EXEC["Handler Execution<br/>(HandlerPorts + StitchBindingsView)"]
        L5["L5 Outbound Ledger &<br/>Unified Trace / Replay"]
    end

    BP1 --> REG
    BP2 --> REG
    BP3 --> REG
    REG --> CAT --> FORM --> ACT
    ACT --> ST
    ST --- BND
    ST --> CL
    MAP --> CL
    ENT --> CL
    CL --> SYNC
    SYNC --> G1 --> RUN --> EXEC --> L5
    SYNC --> G2 --> RUN
```

> **Atomic Config Sync Invariant:** `ip.stitch_connection_bindings` is an aggregate-owned child table of `ip.stitches`, **not** a standalone `REPLICATION_GRAPH` entity. `SqlAlchemyStitchRepository.save()` flushes binding rows inside the same transaction and embeds sorted, ordered `bindings` inside the `IpConfigEntityType.STITCH` changelog payload so Data Plane snapshots and deltas update atomically with zero torn state.

### 2.2 Entity Relationship Diagram (Control Plane & Data Plane)

```mermaid
erDiagram
    ip_connections {
        varchar id PK
        varchar tenant_id UK "UNIQUE(id, tenant_id)"
        varchar app_id
        varchar status
    }

    ip_connection_entities {
        varchar id PK
        varchar tenant_id UK "UNIQUE(id, tenant_id)"
        varchar connection_id FK
        varchar stream_name
        varchar canonical_entity_type
        jsonb primary_key
    }

    ip_mapping_specs {
        varchar id PK
        varchar tenant_id UK "UNIQUE(id, tenant_id)"
        varchar source_type
        varchar target_connection_id FK
        boolean is_active
    }

    ip_stitches {
        varchar id PK "ip_stch_*"
        varchar tenant_id UK "UNIQUE(id, tenant_id)"
        varchar blueprint_id
        int blueprint_version
        varchar status "DRAFT | ACTIVE | PAUSED"
        varchar canonical_event_type
        varchar source_connection_entity_id FK "nullable, RESTRICT"
        varchar source_canonical_type "nullable"
        varchar mapping_spec_id FK "nullable, SET NULL"
        jsonb condition
        jsonb config
        varchar idempotency_key_field
        varchar concurrency_key_field
    }

    ip_stitch_connection_bindings {
        varchar stitch_id PK,FK "CASCADE"
        varchar tenant_id PK,FK "Composite tenant isolation"
        varchar slot_key PK
        varchar connection_id PK,FK "Composite FK RESTRICT"
        int position "CHECK >= 0, UNIQUE per slot"
    }

    dp_workflow_runs {
        varchar id PK
        varchar tenant_id
        varchar trigger_id "stitch.id"
        varchar resource_scope_id "primary dest conn or null"
        jsonb context_metadata "domain-agnostic StitchBindingsView snapshot"
    }

    ip_connections ||--o{ ip_connection_entities : "defines"
    ip_connections ||--o{ ip_stitch_connection_bindings : "bound (RESTRICT)"
    ip_stitches ||--o{ ip_stitch_connection_bindings : "owns (CASCADE)"
    ip_connection_entities |o--o{ ip_stitches : "source entity (RESTRICT)"
    ip_mapping_specs |o--o{ ip_stitches : "projects (SET NULL)"
    ip_stitches ||..o{ dp_workflow_runs : "replicated via config_sync"
```

### 2.3 Use Case #1 — Simple Transactional Sync (Gear 1)

```mermaid
sequenceDiagram
    participant Src as Source Connection<br/>(e.g. Landis+Gyr / Simulator)
    participant Hub as Gear 1 Hub<br/>(L1 -> L2 -> L3)
    participant Router as DispatchCanonicalEventToStitches
    participant Run as workflow_runs<br/>(context_metadata)
    participant BP as Blueprint Handler<br/>(Generic Sync or Domain ERP)
    participant Dest as Bound Destination<br/>(e.g. SAP IS-U Prod)

    Src->>Hub: Pull / Webhook record arrives
    Hub->>Hub: Dedup (L2) + Normalize (L3 or Tier-B entity:<id>)
    Hub->>Router: Emit Canonical / Entity Change Event
    Router->>Router: Match ACTIVE Stitches by event_route + evaluate ConditionGroup
    Router->>Run: StartRun(context_metadata=StitchBindingsView, idempotency_key, concurrency_key)
    Run->>BP: Invoke handler with HandlerPorts(bindings, http_for, mapping_specs)
    BP->>BP: Apply MappingSpec (if bound) or Domain Transformer
    BP->>Dest: Deliver via ports.http_for("destination")
    Dest-->>BP: 200 OK (external_id)
    BP-->>Hub: Persist L5 OutboundRecord + GEM Link + Trace Events
```

### 2.4 Use Case #2 — MDM ↔ Multi-HES Async Multi-Transport Flow (Gear 2)

```mermaid
sequenceDiagram
    participant MDM as Bound MDM Connection
    participant Router as Stitch Router<br/>(Single Stitch: energy.mdm_hes_extract)
    participant ReqLeg as Route 1: energy.mdm_hes_extract<br/>(on command.mdm.hes_extract)
    participant Slice as Child: energy.dispatch_hes_slice<br/>(visibility=INTERNAL)
    participant HES as Bound HES Sources<br/>(Landis+Gyr, Itron, Siemens)
    participant Gear2 as Gear 2 Columnar Engine<br/>(Buffer -> Process -> S3 Artifact)
    participant RetLeg as Route 2: energy.deliver_gear2_batch_to_mdm<br/>(on ip.interval_batch.processed)

    MDM->>Router: Inbound command.mdm.hes_extract (correlation_id, range, meters)
    Router->>ReqLeg: StartRun with context_metadata (mdm, hes_sources[], pickup_channels[], config)
    par Fan-out daily slices per bound HES (propagates context_metadata)
        ReqLeg->>Slice: ports.jobs.spawn(DISPATCH_HES_SLICE, connection_id=hes.connection_id)
        Slice->>HES: Dispatch vendor REST / SOAP / EnergyIP extract request
    end
    Note over HES,Gear2: HES returns asynchronously via HTTP/Webhook (Implemented)<br/>or SFTP/S3/Kafka Gear 2 Pickup Channels (Phase 6)
    HES-->>Gear2: BufferRawIntervalBatch (L0/L1 S3 + BatchManifest with correlation_id)
    Gear2->>Gear2: ProcessIntervalBatch (Arrow/DuckDB VEE + upload real s3:// L3 artifact)
    Gear2->>Router: Emit ip.interval_batch.processed (batch_id, correlation_id, l3_canonical_uri, bytes)
    Router->>RetLeg: Match SAME Stitch Route 2 -> StartRun with shared StitchBindingsView
    RetLeg->>MDM: Stream immediately to ports.bindings.require_connection("mdm")<br/>(Kafka or SFTP/S3 claim-check by size threshold)
```

---

## 3. Domain Model, Error Taxonomy & Hexagonal Ports (Clean V1)

### 3.1 Pure Domain `BlueprintManifest` ([blueprint.py](../packages/ip/src/ip/engine/domain/stitch/blueprint.py))
Zero third-party imports (no `jsonschema`, no Pydantic, no SQLAlchemy):

```python
class BlueprintVisibility(StrEnum):
    PUBLIC = "PUBLIC"       # Listed in Blueprint Catalog API & Stitch Creation UI
    INTERNAL = "INTERNAL"   # Child / sub-route handler; strictly hidden from catalog & direct registration


class ProcessingLane(StrEnum):
    GEAR_1_TRANSACTIONAL = "GEAR_1_TRANSACTIONAL"
    GEAR_2_BATCH_COLUMNAR = "GEAR_2_BATCH_COLUMNAR"
    ORCHESTRATION = "ORCHESTRATION"


class BlueprintTriggerMode(StrEnum):
    FIXED_EVENT = "FIXED_EVENT"             # Code declares explicit event_routes
    HUB_ENTITY_PICKER = "HUB_ENTITY_PICKER" # Built-in generic sync: operator picks Hub Entity
    GEAR2_BATCH = "GEAR2_BATCH"             # Triggered by ip.interval_batch.processed
    INBOUND_COMMAND = "INBOUND_COMMAND"     # Triggered by command.* (+ optional async return routes)


class SlotCardinality(StrEnum):
    SINGLE = "SINGLE"
    MULTIPLE = "MULTIPLE"


class SlotRole(StrEnum):
    SOURCE = "SOURCE"
    DESTINATION = "DESTINATION"
    TRANSPORT = "TRANSPORT"
    BIDIRECTIONAL = "BIDIRECTIONAL"


class ConfigFieldType(StrEnum):
    STRING = "STRING"
    INTEGER = "INTEGER"
    BOOLEAN = "BOOLEAN"
    SELECT = "SELECT"


@dataclass(frozen=True)
class BlueprintEventRoute:
    """One event subscription handled by a single Stitch activation."""

    canonical_event_type: str
    target_handler_id: str
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""


@dataclass(frozen=True)
class ConnectionSlotSpec:
    """Declarative connection requirement rendered dynamically in the Stitch UI."""

    key: str                                    # ^[a-z][a-z0-9_]{1,63}$
    label: str
    description: str = ""
    role: SlotRole = SlotRole.DESTINATION
    cardinality: SlotCardinality = SlotCardinality.SINGLE
    required: bool = True
    allowed_app_ids: tuple[str, ...] = ()       # Empty = any app compatible with role/categories
    allowed_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlueprintConfigFieldSpec:
    """Pure domain typed parameter specification (zero external JSON Schema library in domain/)."""

    key: str
    label: str
    field_type: ConfigFieldType
    description: str = ""
    required: bool = False
    default: str | int | bool | None = None
    enum_values: tuple[str, ...] = ()
    min_value: int | None = None
    max_value: int | None = None


@dataclass(frozen=True)
class BlueprintStepSpec:
    """Declarative static topology step metadata surfaced on Blueprint detail responses."""

    step_id: str
    label: str
    handler_id: str
    description: str = ""


@dataclass(frozen=True)
class BlueprintManifest:
    """Code-owned immutable contract for an Integration Workflow Blueprint."""

    id: str
    name: str
    description: str
    category: str = "General"
    visibility: BlueprintVisibility = BlueprintVisibility.PUBLIC
    processing_lane: ProcessingLane = ProcessingLane.GEAR_1_TRANSACTIONAL
    trigger_mode: BlueprintTriggerMode = BlueprintTriggerMode.FIXED_EVENT
    event_routes: tuple[BlueprintEventRoute, ...] = ()
    connection_slots: tuple[ConnectionSlotSpec, ...] = ()
    supports_mapping_spec: bool = False
    mapping_target_slot_key: str | None = None  # e.g. "destination" when supports_mapping_spec=True
    supports_filter_condition: bool = True
    config_fields: tuple[BlueprintConfigFieldSpec, ...] = ()
    steps: tuple[BlueprintStepSpec, ...] = ()
    tags: tuple[str, ...] = ()
    version: int = 1
```

**Domain Invariants:**
1. If `visibility == PUBLIC` and `trigger_mode != HUB_ENTITY_PICKER`, `event_routes` must be non-empty and every route must have non-empty `canonical_event_type` and `target_handler_id`.
2. If `supports_mapping_spec` is `True`, `mapping_target_slot_key` must reference a `SINGLE` slot present in `connection_slots`.
3. `ConnectionSlotSpec.key` and `BlueprintConfigFieldSpec.key` values must be unique within a manifest.
4. `validate_config(config: JsonDict) -> Result[JsonDict, InvalidStitchConfigError]` executes pure domain validation against `config_fields` (applying defaults, verifying types, bounds, required fields, and enum membership).

### 3.2 Clean V1 `Stitch` Aggregate ([stitch.py](../packages/ip/src/ip/engine/domain/stitch/stitch.py))
- **ID Prefix:** `ID_PREFIX: ClassVar[str] = IpIdPrefix.STITCH.value` (`"ip_stch"`). Always server-generated via `seedwork.utils.generate_id(Stitch.ID_PREFIX)` — client-supplied `stitch_id` is removed.
- **3-State Lifecycle Enum:**
  ```python
  class StitchStatus(StrEnum):
      DRAFT = "DRAFT"     # Never activated; may hold PENDING_AUTH connections until activation
      ACTIVE = "ACTIVE"   # Live event routing; all required slots must be ACTIVE connections
      PAUSED = "PAUSED"   # Previously active, temporarily suspended
  ```
- **Fields (Clean V1 — dead fields removed):**
  - `id: str`, `tenant_id: str`, `blueprint_id: str`, `blueprint_version: int`
  - `status: StitchStatus` (`DRAFT` | `ACTIVE` | `PAUSED`)
  - `name: str`, `description: str`
  - `bindings: dict[str, tuple[str, ...]]` (slot key → ordered connection IDs)
  - `source_connection_entity_id: str | None = None` (mutually exclusive with `source_canonical_type`)
  - `source_canonical_type: str | None = None`
  - `mapping_spec_id: str | None = None`
  - `condition: StitchCondition | None = None`
  - `config: JsonDict`
  - **Server-derived internal routing fields (never client-supplied):**
    - `canonical_event_type: str` (primary event type — for `HUB_ENTITY_PICKER`, `source_canonical_type` or `f"entity:{source_connection_entity_id}"`; for multi-route Blueprints, `event_routes[0].canonical_event_type`)
    - `idempotency_key_field: str`, `concurrency_key_field: str`
- **Methods:**
  - `primary_connection_id(slot_key: str = "destination") -> str | None`
  - `update_activation(...)` — edits `name`, `description`, `bindings`, `source_connection_entity_id`, `source_canonical_type`, `mapping_spec_id`, `condition`, `config`, and `status` (`DRAFT`/`ACTIVE`/`PAUSED`), emitting `StitchUpdatedEvent`. `blueprint_id` is immutable.
  - `mark_deleted()` — emits `StitchDeletedEvent`, drained automatically in `SqlAlchemyStitchRepository.delete(stitch: Stitch)`.

### 3.3 `Result[T, E]` Error Taxonomy ([exceptions.py](../packages/ip/src/ip/engine/domain/exceptions.py))

| `IpErrorCode` | `IpError` Value Object | HTTP Status | Trigger Condition |
|---|---|---|---|
| `BLUEPRINT_NOT_FOUND` | `BlueprintNotFoundError` | `404` | Unknown `blueprint_id` (or requesting `GET /blueprints/{id}` for an `INTERNAL` handler) |
| `BLUEPRINT_INTERNAL_NOT_SELECTABLE` | `BlueprintInternalNotSelectableError` | `422` | `POST /stitches` targets an `INTERNAL` child handler |
| `BLUEPRINT_IMMUTABLE` | `BlueprintImmutableError` | `422` | `PATCH /stitches/{id}` attempts to change `blueprint_id` |
| `INVALID_STITCH_BINDINGS` | `InvalidStitchBindingsError` | `422` | Missing required slot, unknown slot, `SINGLE` cardinality exceeded, unknown/cross-tenant connection, non-`ACTIVE` connection on activation, or app/role incompatibility |
| `INVALID_STITCH_CONFIG` | `InvalidStitchConfigError` | `422` | `config` violates `BlueprintManifest.config_fields` |
| `MAPPING_SPEC_NOT_SUPPORTED` | `MappingSpecNotSupportedError` | `422` | `mapping_spec_id` supplied when `blueprint.supports_mapping_spec == False` |
| `SOURCE_ENTITY_NOT_FOUND` | `SourceEntityNotFoundError` | `404` | `source_connection_entity_id` or `source_canonical_type` missing/not owned by tenant |
| `CONNECTION_IN_USE` | `ConnectionInUseError` | `409` | `DeleteConnectionUseCase` detects connection bound in `ip.stitch_connection_bindings` or referenced by `source_connection_entity_id` (returns `stitch_ids` + `slot_keys`) |

*(Replaces `HANDLER_NOT_FOUND` cleanly under V1.)*

### 3.4 `BlueprintRegistryPort` & `tach.toml` Compliance
- Add `BlueprintRegistryPort` in [blueprint_registry_port.py](../packages/ip/src/ip/engine/ports/outbound/blueprint_registry_port.py) (`ip.engine.ports` depends only on `ip.engine.domain`):
  - `list_public() -> tuple[BlueprintManifest, ...]`
  - `get_public(blueprint_id: str) -> BlueprintManifest | None`
  - `get_any(blueprint_id: str) -> BlueprintManifest | None`
- `IpHandlerRegistry` ([ip_handler_registry.py](../packages/ip/src/ip/engine/adapters/outbound/stitches/ip_handler_registry.py)) implements **both** `IpHandlerRegistrarPort` (registering `(manifest, fn)` — forwarding only generic `HandlerSpec` to `orchestration`'s `InMemoryHandlerRegistry`) and `BlueprintRegistryPort`.
- Retain and return `(handler_registry, blueprint_registry)` from `create_solution_handler_registry()` ([registry_loader.py](../packages/ip/src/ip/solutions/registry_loader.py)), wiring `BlueprintRegistryPort` through `Container`, `IpApiProviderPort`, `IpApiProvider`, and `dependencies.py:get_blueprint_registry()`.
- **Zero `tach.toml` violations:** `orchestration` remains 100% generic; `ip.engine.application` depends strictly on `BlueprintRegistryPort` in `ip.engine.ports`.

### 3.5 Multi-Connection `HandlerPorts` & Safety Guarantees ([handler_ports.py](../packages/ip/src/ip/engine/ports/outbound/handler_ports.py))

```python
@dataclass(frozen=True)
class BoundConnection:
    """Hydrated connection reference available to handlers without Control Plane lookups."""

    connection_id: str
    app_id: str


@dataclass(frozen=True)
class StitchBindingsView:
    """Immutable start-time snapshot of a Stitch's bindings and config."""

    stitch_id: str
    blueprint_id: str
    bindings: Mapping[str, tuple[BoundConnection, ...]] = field(default_factory=dict)
    config: JsonDict = field(default_factory=dict)
    mapping_spec_id: str | None = None
    source_connection_entity_id: str | None = None
    source_canonical_type: str | None = None

    def get_connection(self, slot_key: str) -> BoundConnection | None:
        items = self.bindings.get(slot_key, ())
        return items[0] if items else None

    def connections(self, slot_key: str) -> tuple[BoundConnection, ...]:
        return self.bindings.get(slot_key, ())

    def connection_ids(self, slot_key: str) -> tuple[str, ...]:
        return tuple(c.connection_id for c in self.bindings.get(slot_key, ()))

    def require_connection(self, slot_key: str) -> Result[BoundConnection, InvalidStitchBindingsError]:
        conn = self.get_connection(slot_key)
        if conn is None:
            return Result.fail(
                InvalidStitchBindingsError.missing_required_slot(self.stitch_id, slot_key)
            )
        return Result.ok(conn)
```

**Adapter Hardening Required in [ip_handler_ports_adapter.py](../packages/ip/src/ip/engine/adapters/outbound/stitches/ip_handler_ports_adapter.py) & [outbound_http_delivery_adapter.py](../packages/ip/src/ip/engine/adapters/outbound/stitches/outbound_http_delivery_adapter.py):**
1. **Scoped Transport Factories on `HandlerPorts`:** Add `bindings: StitchBindingsView`, `http_for(connection_id: str) -> HttpClient`, `sftp_for(connection_id: str) -> SftpClient`, `kafka_for(connection_id: str) -> KafkaProducer`.
2. **Idempotency Sequence Non-Collision:** Share **one** thread-safe monotonic counter (`itertools.count(1)` under a lock) across all transport clients created inside a single `HandlerPorts` invocation, and namespace ledger keys by `(scope.idempotency_key, target_connection_id, seq)` — eliminating collisions when one handler calls `http_for(conn_a)` and `http_for(conn_b)`.
3. **Uniform Authorization Guard:** Enforce `target_connection_id in authorized_connection_ids` (all bound connection IDs in `StitchBindingsView` + `scope.resource_scope_id`) inside the underlying `_execute_request()` / `publish_batch()` / `upload()` adapters for **every** call (including `ports.http.send({"connection_id": ...})`), rejecting unauthorized cross-connection attempts as terminal `VALIDATION_REJECTED` failures.
4. **Explicit `target_connection_id` Across All Adapters:**
   - Pass explicit `target_connection_id` into `OutboundKafkaDeliveryAdapter` and `OutboundSftpDeliveryAdapter` (removing hardcoded `scope.resource_scope_id`).
   - Add `connection_id: str | None = None` to `DeliveryResult` so `GemDependencyCoordinator.on_completed_in_uow` (`HandlerTag.GEM_LINK`) resolves the exact destination connection even when `scope.resource_scope_id` is `None`.
   - Add optional `dest_connection_id: str = ""` to `WaitForGem` and `GemClient.get_id(...)` (defaulting to `bindings.get_connection("destination")` / `scope.resource_scope_id`).
   - Require explicit `connection_id` (or fallback to `bindings.get_connection("destination")`) in `_ReplicaReaderAdapter.upsert(...)`.
5. **Pure `orchestration` Runtime Envelope (`context_metadata`):**
   - Add domain-agnostic `context_metadata: JsonDict = field(default_factory=dict)` to `StartRunCommand` → `WorkflowRun` (`workflow_runs.context_metadata JSONB NOT NULL DEFAULT '{}'::jsonb`) → `ClaimedStepDTO` → `HandlerExecutionScope`.
   - `_WorkflowJobSpawnerAdapter._start_child_run()` automatically forwards `context_metadata=self._scope.context_metadata` to all spawned/delayed child jobs so child handlers (`dispatch_hes_slice`, `check_outage_escalation`) receive the exact start-time `StitchBindingsView` snapshot with zero `input_payload` pollution and zero `orchestration` domain coupling.
   - **Live V1 Orchestration Primitives:** Handlers today compose flows using `replicas` state + `jobs.spawn` + `jobs.schedule_delayed` + `WaitForGem`. Generic `WaitForSignal` + `ForEach` `parent_step_run_id` rollup in `DispatchCanonicalEventToStitchesUseCase` is tracked as a dedicated post-V1 orchestration enhancement (not claimed as zero-engine-change today).

---

## 4. Database Schema, Single Migrations & Config Sync

### 4.1 Global Control Plane Migration ([0001_initial_global_schema.py](../packages/ip/src/ip/engine/adapters/outbound/database/migrations/global/versions/0001_initial_global_schema.py))
1. **Composite Tenant Unique Keys:** Add `UNIQUE (id, tenant_id)` on `ip.connections` (`uq_ip_connections_id_tenant`), `ip.mapping_specs` (`uq_ip_mapping_specs_id_tenant`), and `ip.connection_entities` (`uq_ip_connection_entities_id_tenant`).
2. **Amend `ip.stitches`:**
   - Standardize on `PRIMARY KEY (id)` + `UNIQUE (id, tenant_id)` (`uq_ip_stitches_id_tenant`). **Drop** `uq_ip_stitches_concrete_id`, `target_connection_id`, `ix_ip_stitches_target_connection_id`, `linked_stitch_id`, and `is_active`.
   - Rename `target_workflow_id` → `blueprint_id VARCHAR(128) NOT NULL` + add `blueprint_version INTEGER NOT NULL DEFAULT 1`.
   - Add `status VARCHAR(16) NOT NULL DEFAULT 'DRAFT'` (`CHECK (status IN ('DRAFT', 'ACTIVE', 'PAUSED'))`).
   - Add `source_connection_entity_id VARCHAR(64) NULL` with composite `FOREIGN KEY (source_connection_entity_id, tenant_id) REFERENCES ip.connection_entities (id, tenant_id) ON DELETE RESTRICT`.
   - Add `source_canonical_type VARCHAR(128) NULL` + `CHECK (NOT (source_connection_entity_id IS NOT NULL AND source_canonical_type IS NOT NULL))`.
   - Add `config JSONB NOT NULL DEFAULT '{}'::jsonb`.
3. **Create `ip.stitch_connection_bindings`:**
   ```sql
   CREATE TABLE ip.stitch_connection_bindings (
       stitch_id      VARCHAR(64)  NOT NULL,
       tenant_id      VARCHAR(128) NOT NULL,
       slot_key       VARCHAR(64)  NOT NULL,
       connection_id  VARCHAR(64)  NOT NULL,
       position       INTEGER      NOT NULL DEFAULT 0 CHECK (position >= 0),
       created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
       PRIMARY KEY (stitch_id, tenant_id, slot_key, connection_id),
       UNIQUE (stitch_id, tenant_id, slot_key, position),
       FOREIGN KEY (stitch_id, tenant_id)
           REFERENCES ip.stitches (id, tenant_id) ON DELETE CASCADE,
       FOREIGN KEY (connection_id, tenant_id)
           REFERENCES ip.connections (id, tenant_id) ON DELETE RESTRICT
   );
   CREATE INDEX ix_ip_stitch_bindings_tenant_conn
       ON ip.stitch_connection_bindings (tenant_id, connection_id);
   ```

### 4.2 Tenant Data Plane Migration ([0001_engine_core_schema.py](../packages/ip/src/ip/engine/adapters/outbound/database/migrations/tenant/versions/0001_engine_core_schema.py))
- Add `context_metadata JSONB NOT NULL DEFAULT '{}'::jsonb` to `workflow_runs`.
- **Zero other tenant table changes** required (`ip_batch_manifests.l3_canonical_uri` already exists and now holds real `s3://...` URIs).

### 4.3 Local Schema Drift Reconciler ([reconcile_schema_drift.py](../../../infra/local/scripts/reconcile_schema_drift.py))
- **Replace/remove** legacy blocks (`L2253–2441`) that re-add `target_connection_id`, `linked_stitch_id`, `uq_ip_stitches_concrete_id`, and `PLATFORM_TENANT_ID` migrations.
- Chunk-delete any legacy `tenant_id = PLATFORM_TENANT_ID` rows in `ip.stitches`, migrate `is_active` → `status`, create `ip.stitch_connection_bindings` + composite tenant unique constraints, and add `workflow_runs.context_metadata` on tenant shards.

### 4.4 Queue-Free Config Sync & Repository Integrity
1. **`IP_REPLICATION_GRAPH` ([config_replication_graph.py](../packages/ip/src/ip/engine/domain/config_replication_graph.py)):** Update `STITCH` to `depends_on=(CONNECTION, CONNECTION_ENTITY, MAPPING_SPEC)` with `include_shared=False`.
2. **Deterministic Serialization ([config_payloads.py](../packages/ip/src/ip/engine/domain/config_payloads.py)):** `stitch_to_config_payload()` serializes `blueprint_id`, `blueprint_version`, `status`, `bindings` (`{k: list(v) for k, v in sorted(stitch.bindings.items())}` preserving `position` order), `source_connection_entity_id`, `source_canonical_type`, `config`, and `event_routes` so `compute_payload_checksum()` is 100% identical across snapshots, deltas, and LKG disk reloads.
3. **`SqlAlchemyStitchRepository` ([stitch_repository.py](../packages/ip/src/ip/engine/adapters/outbound/database/control_plane/stitch_repository.py)):**
   - Remove all `PLATFORM_TENANT_ID` dual-tenant queries and `list_owned_by_tenant` split; enforce strict `tenant_id == tenant_id` everywhere.
   - Eager-load `selectinload(StitchRecord.bindings)` ordered by `(slot_key, position)` on all async reads.
   - In `save()`: replace `StitchConnectionBindingRecord` rows and `flush()` **before** `record_config_changelog_entry()` so FK failures abort cleanly; bump `StitchRecord.updated_at` whenever bindings change.
   - Fix `delete(self, stitch: Stitch) -> None` to drain `stitch.mark_deleted()` to `ip.outbox` alongside the `DELETE` changelog entry.
   - Add `list_by_connection_id(tenant_id: str, connection_id: str) -> Sequence[Stitch]` backed by `ix_ip_stitch_bindings_tenant_conn` (powers `DeleteConnectionUseCase` `409 CONNECTION_IN_USE` and `GET /ip/stitches?connection_id=...`).
4. **Fail-Closed Sink Parsing ([ip_stitch_catalog_sink.py](../packages/ip/src/ip/engine/adapters/outbound/config_sync/ip_stitch_catalog_sink.py)):** Parse `bindings`, `config`, `status`, and `event_routes` with structured `logger.error` + fail-closed rejection on malformed payloads; index **every** `event_route.canonical_event_type` per Stitch in `StitchCatalogRegistryPort`.
5. **Control Plane Lookup Clarity:** Data Plane workers perform **zero Control Plane lookups for Stitch routing, bindings, or config** (all served locally from `config_sync`); outbound delivery credentials remain Control-Plane-resolved via `TokenManagerService` (OAuth2 refresh + KMS decryption).

---

## 5. First-Class Reference Blueprints & Dual-Gear Routing

### 5.1 Use Case #1A — Built-In Generic Hub Sync (`platform.entity_destination_sync`, Gear 1 — Implemented)
- **Replaces:** `BUILT_IN_MAPPED_DELIVERY_HANDLER_ID` (`ip.deliver_mapped_record`) cleanly ([mapped_delivery_handler.py](../packages/ip/src/ip/engine/adapters/outbound/stitches/mapped_delivery_handler.py)).
- **Manifest:**
  - `id`: `"platform.entity_destination_sync"`, `name`: `"Sync Hub Entity to Destination"`, `category`: `"Data Sync"`, `visibility`: `PUBLIC`, `processing_lane`: `GEAR_1_TRANSACTIONAL`, `trigger_mode`: `HUB_ENTITY_PICKER`
  - `connection_slots`: `(ConnectionSlotSpec(key="destination", label="Destination Connection", role=SlotRole.DESTINATION, cardinality=SlotCardinality.SINGLE, required=True),)`
  - `supports_mapping_spec`: `True`, `mapping_target_slot_key`: `"destination"`, `supports_filter_condition`: `True`
  - `config_fields`:
    - `target_path` (`STRING`, optional — overrides API path on destination; defaults to attached `MappingSpec.target_entity_name` or canonical type)
    - `write_operation` (`SELECT`, default `"UPSERT"`, enum `("UPSERT", "CREATE", "UPDATE")`)
    - `response_id_path` (`STRING`, optional — extracts destination external ID for GEM link)
- **Built-In Declarative GEM Crosswalks & Auto-Parking (`MappingSpec.project_with_gem`):**
  - `MappingRuleType.GEM_LOOKUP` ([mapping_spec.py](../packages/ip/src/ip/engine/domain/mapping/mapping_spec.py)) already resolves foreign IDs against GEM at projection time and automatically returns `WaitForGem` when a parent entity (e.g., Vendor Account) has not yet synced — with zero developer code required.
- **Replica-Only Stream Routing Parity (Tier-B Implemented):**
  - `GenericSchemaNormalizer` ([registries.py](../packages/ip/src/ip/engine/domain/normalization/registries.py)) emits `f"entity:{context.connection_entity_id}"` when `canonical_type` is empty (preventing cross-connection `"ORDERS"` collisions).
  - `_recover_noop_canonical_changes` (`process_inbound_range_use_case.py`) and standalone handlers (`handle_canonical_record_changed` / `handle_normalized_record_created` in `ip_orchestrator_route_registry.py`) fall back to `uow.replica_records` when a Tier-B stream has no `normalized_records` table row.
  - `RegisterStitchUseCase` derives `canonical_event_type`, `idempotency_key_field`, and `concurrency_key_field` automatically from `ConnectionEntity.primary_key[0]` (or canonical natural key) — 100% hidden in UI.

### 5.2 Use Case #1B — Domain Gear 1 Blueprints (Implemented)
- **`energy.sync_meter_reading_erp`:** `PUBLIC`, `GEAR_1_TRANSACTIONAL`, `FIXED_EVENT` (`event_routes=[(energy.mdm_meter_reading -> energy.sync_meter_reading_erp, idem="event_id", conc="meter_serial_number")]`), `slots=[destination]`, `supports_mapping_spec=False`.
- **`energy.handle_outage_detected` / `energy.handle_outage_restored`:** `PUBLIC`, `GEAR_1_TRANSACTIONAL`, `FIXED_EVENT`, `supports_mapping_spec=False`.
- **`tms.load_tender_erp_sync`** *(aligned ID replacing `tms.load_tender_erp_sync_stitch`)*: `PUBLIC`, `GEAR_1_TRANSACTIONAL`, `FIXED_EVENT` (`tms.load`), `slots=[destination]`, `supports_mapping_spec=False`.
- **Internal Child Handlers (`visibility=INTERNAL` — hidden from catalog):** `energy.dispatch_hes_slice`, `energy.check_outage_escalation`, `energy.deliver_gear2_batch_to_mdm`, `energy.publish_intervals_kafka`.
- **Legacy Transactional Sample Blueprints (Current State → Phase 5.1 Cleanup):** `workflow.shopify_orders_to_sap` and `workflow.sync_alpha_to_sink` are currently still registered as `PUBLIC` in [registry_loader.py](../packages/ip/src/ip/solutions/registry_loader.py) (explaining the 8 cards currently visible in `CreateStitchPage`); Phase 5.1 demotes them to `INTERNAL` / test-only fixtures and scopes vertical Blueprints by tenant entitlement.

### 5.3 Use Case #2 — Energy MDM ↔ Multi-HES Async Extraction (`energy.mdm_hes_extract`, Gear 2 — Implemented)
- **Manifest ([handlers.py](../packages/ip/src/ip/solutions/domains/energy/handlers.py)):**
  - `id`: `"energy.mdm_hes_extract"`, `name`: `"MDM Historical Interval Extract (Multi-HES)"`, `category`: `"Energy & AMI"`, `visibility`: `PUBLIC`, `processing_lane`: `GEAR_2_BATCH_COLUMNAR`, `trigger_mode`: `INBOUND_COMMAND`
  - **`event_routes` (Single Stitch, Dual-Leg Routing):**
    1. `BlueprintEventRoute(canonical_event_type="command.mdm.hes_extract", target_handler_id="energy.mdm_hes_extract", idempotency_key_field="correlation_id")`
    2. `BlueprintEventRoute(canonical_event_type="ip.interval_batch.processed", target_handler_id="energy.deliver_gear2_batch_to_mdm", idempotency_key_field="batch_id")`
  - `connection_slots`:
    1. `mdm`: `SINGLE`, `BIDIRECTIONAL`, `required=True`
    2. `hes_sources`: `MULTIPLE`, `SOURCE`, `required=True` *(vendor manifests `landis_gyr`, `itron`, `siemens_energyip` registered in catalog — plus `http` / `universal_simulator` allowed for sandbox testing; handler resolves `HesVendor` from `BoundConnection.app_id`)*
    3. `pickup_channels`: `MULTIPLE`, `TRANSPORT`, `required=False` *(SFTP / Kafka / S3 connections)*
  - `supports_mapping_spec`: `False`, `supports_filter_condition`: `True`
  - `config_fields`: `mdm_delivery_topic` (`STRING`, default `"mdm.meter_readings.inbound"`), `max_extract_days` (`INTEGER`, default `90`, min `1`, max `365`).
- **Gear 2 Engine Plumbing (Implemented in Phases 1–4, Extended in Phase 6):**
  1. **Command Stream Routing (Implemented):** Checks `stream_def.stream_type == "COMMAND"` explicitly in `IpOrchestratorRouteRegistry` so `command.mdm.hes_extract` triggers deterministically without string heuristics.
  2. **Real S3 L3 Artifact Persistence (Implemented):** `ProcessIntervalBatchUseCase` uploads normalized L3 canonical bytes via `PayloadStoragePort` before committing `BatchManifest`, storing a real `s3://...` `l3_canonical_uri` (replacing synthetic `columnar://...`), read by `energy.deliver_gear2_batch_to_mdm` to stream records immediately to Kafka via `ports.kafka_for(mdm_conn.connection_id)`.
  3. **Gear 2 Stitch Dispatch (Implemented):** `IpOrchestratorRouteRegistry` subscribes to `IpEventType.INTERVAL_BATCH_PROCESSED` (retiring dead `EnergyEventType.INTERVALS_NORMALIZED`) and dispatches `DispatchCanonicalEventToStitchesCommand` with `batch_id`, `connection_id`, `stream_name`, `correlation_id`, `l3_canonical_uri`, `valid_canonical_count`, and `payload_size_bytes`.
  4. **Multi-Transport Pickup Channels & Claim-Check Threshold (Phase 6):** Phases 1–4 support HTTP/Webhook Gear 2 ingress (`POST /intervals/ingress/{connection_id}`) + immediate Kafka return delivery; **Phase 6** adds lane-aware SFTP/Kafka pull-channel routing into `BufferRawIntervalBatchUseCase`, `large_batch_threshold_mb` SFTP/S3 claim-check fallback, and external `S3Connector` + `s3_for(connection_id)`.

---

## 6. Clean V1 API Contracts & Local PDP AuthZ Matrix

### 6.1 Endpoint & RBAC Matrix (All Endpoints Fail-Closed `503 AUTHZ_UNAVAILABLE`)

| Method & Path | Capability | Use Case / Purpose |
|---|---|---|
| `GET /api/v1/tenants/{tenant_id}/ip/blueprints` | `ip:flows:read` | `ListBlueprintsUseCase` — returns `PUBLIC` `BlueprintHttpResponse[]` only |
| `GET /api/v1/tenants/{tenant_id}/ip/blueprints/{blueprint_id}` | `ip:flows:read` | `GetBlueprintUseCase` — single `PUBLIC` Blueprint + static step topology (`404` for unknown/`INTERNAL`) |
| `GET /api/v1/tenants/{tenant_id}/ip/entities` | `ip:flows:read` | `ListTenantHubEntitiesUseCase` — tenant-wide Hub Entities (Canonical + Replica-Only Streams) for `HUB_ENTITY_PICKER` |
| `GET /api/v1/tenants/{tenant_id}/ip/stitches` | `ip:flows:read` | `ListStitchesUseCase` — optional `?connection_id=...&blueprint_id=...&status=...` filters (PostgreSQL-backed, `include_shared=False`) |
| `GET /api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}` | `ip:flows:read` | `GetStitchUseCase` — full `StitchHttpResponse` |
| `POST /api/v1/tenants/{tenant_id}/ip/stitches` | `ip:flows:write` | `RegisterStitchUseCase` — creates `DRAFT` or `ACTIVE` Stitch (`201`) |
| `PATCH /api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}` | `ip:flows:write` | `UpdateStitchUseCase` — edits bindings, mapping, filter, config, metadata, or `status` (`ACTIVE`/`PAUSED`); `extra="forbid"` + `422 BLUEPRINT_IMMUTABLE` on `blueprint_id` |
| `DELETE /api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}` | `ip:flows:write` | `DeleteStitchUseCase` — deletes tenant-owned Stitch (`204`), draining `StitchDeletedEvent` |
| `GET /api/v1/tenants/{tenant_id}/ip/stitches/runs` | `ip:flows:read` | `ListStitchRunsUseCase` (supports `?stitch_id=...&blueprint_id=...`) |
| `POST /api/v1/tenants/{tenant_id}/ip/stitches/dispatch` | `ip:flows:write` | `TriggerStitchEventUseCase` — diagnostic test dispatch by `stitch_id` (deriving event type server-side) |

**Explicit Deletions (Clean V1):**
- Delete `handlers_router.py` (`/ip/handlers`), `ListHandlersUseCase`, `GetHandlerUseCase`.
- Delete `stitch_definitions_router.py` (`/ip/stitches/definitions` list/detail — topology now lives on `GET /ip/blueprints/{blueprint_id}`).
- Delete `PATCH /ip/stitches/{stitch_id}/state` (consolidated cleanly into `PATCH /ip/stitches/{stitch_id}` `{ "status": "ACTIVE" | "PAUSED" }`).
- Extend `CatalogAppSummaryHttpResponse` ([catalog_dtos.py](../packages/ip/src/ip/engine/adapters/inbound/api/dtos/catalog_dtos.py)) with `role: str` (`ConnectorRole`) so the UI filters connections by `SlotRole`.

### 6.2 Full DTO Contracts & Server Validation Rules ([stitch_dtos.py](../packages/ip/src/ip/engine/adapters/inbound/api/dtos/stitch_dtos.py))
- **`BlueprintHttpResponse`:** `id`, `name`, `description`, `category`, `visibility`, `processing_lane`, `trigger_mode`, `event_routes[]` *(used internally by UI to query compatible `GET /mapping-specs?source_type=...`, never rendered as an editable field)*, `connection_slots[]`, `supports_mapping_spec`, `mapping_target_slot_key`, `supports_filter_condition`, `config_fields[]`, `steps[]` (static topology nodes), `tags[]`, `version`.
- **`StitchHttpResponse`:** `id`, `tenant_id`, `blueprint_id`, `blueprint_version`, `canonical_event_type`, `status` (`DRAFT` | `ACTIVE` | `PAUSED`), `is_active`, `name`, `description`, `bindings: dict[str, list[str]]`, `source_connection_entity_id`, `source_canonical_type`, `mapping_spec_id`, `condition`, `config`, `idempotency_key_field`, `concurrency_key_field`.
- **`RegisterStitchHttpRequest` / `UpdateStitchHttpRequest` (`ConfigDict(extra="forbid")`):**
  - Accepts `blueprint_id` (create only; rejected with `422 BLUEPRINT_IMMUTABLE` on update), `name`, `description`, `bindings`, `source_connection_entity_id` (server resolves `source_canonical_type` & event routing automatically), `mapping_spec_id`, `condition`, `config`, `status` (`DRAFT` | `ACTIVE` on create; `DRAFT` | `ACTIVE` | `PAUSED` on update).
  - **Strict Validation in `RegisterStitchUseCase` & `UpdateStitchUseCase` (both inject `BlueprintRegistryPort`):**
    1. Reject unknown or `INTERNAL` `blueprint_id`.
    2. Validate all `ConnectionSlotSpec`s (required slots, cardinality, tenant ownership, `allowed_app_ids`/`allowed_categories`/`role`; enforce `ConnectionStatus.ACTIVE` when `status == ACTIVE`, allowing `PENDING_AUTH` while `DRAFT`).
    3. For `HUB_ENTITY_PICKER`, verify `source_connection_entity_id` belongs to tenant and derive `source_canonical_type`, `canonical_event_type`, `idempotency_key_field`, and `concurrency_key_field`.
    4. If `mapping_spec_id` is set: require `blueprint.supports_mapping_spec == True`, `spec.is_active == True`, `spec.source_type == resolved_event_type`, and `spec.target_connection_id == bindings[blueprint.mapping_target_slot_key][0]`.
    5. Validate `config` via pure domain `BlueprintManifest.validate_config(config)`.
- **Co-Located CQRS Layout:** Co-locate `GetBlueprintQuery` inside `get_blueprint_use_case.py`, `ListTenantHubEntitiesQuery` inside `list_tenant_hub_entities_use_case.py`, and shared response DTOs (`BlueprintSummaryDTO`, `StitchSummaryDTO`) inside `ip/engine/application/use_cases/stitch/responses.py`.

---

## 7. Gold Standard Frontend Architecture (`@soopa/ip-ui` & `@soopa/dashboard`)

### 7.1 Guided Creation & Shared Manifest Form (`CreateStitchPage.tsx`, `EditStitchPage.tsx`)
1. **Step 1 — Choose a Blueprint:** Searchable, categorized card grid from `GET /ip/blueprints` showing human-friendly Name, Description, Lane Badge (`Transactional` / `High-Volume Batch`), and required connection slot pills — **zero** raw handler IDs, **zero** internal child steps.
2. **Step 2 — Shared `StitchBindingFields` Component (100% Manifest-Driven, Reused by Create & Edit):**
   - **Hub Entity Picker** *(when `triggerMode === 'HUB_ENTITY_PICKER'`)*: selects from `GET /ip/entities` (Canonical Entities + Replica-Only Streams with sync tier badges).
   - **Dynamic Connection Slots:** `SINGLE` → `<Select>` with `<ConnectorIcon>`, `MULTIPLE` → multi-select combobox with `<ConnectorIcon>` chips, filtered by `allowedAppIds`, `allowedCategories`, and `CatalogApp.role`.
   - **Field Mapping Picker** *(when `supportsMappingSpec`)*: filtered via `GET /ip/mapping-specs?source_type=<event_type>&target_connection_id=<bound_slot_conn>`, plus inline link to Field Mapper.
   - **Filter Rules** *(when `supportsFilterCondition`)*: collapsible `ConditionRuleBuilder`.
   - **Typed Blueprint Parameters** *(when `configFields.length > 0`)*: auto-rendered inputs (`Input`, numeric input, `<Select>`, `<Switch>`) with defaults and validation.
   - **100% Removed:** `Integration Handler`, `L3 Canonical Event Type`, `Idempotency Key Field`, `Concurrency Key Field`.
3. **Step 3 — Launch Actions:** Name & Description + **`Save as Draft`** (`status: 'DRAFT'`) and **`Create & Activate`** (`status: 'ACTIVE'`).
4. **In-Place Editing (`EditStitchPage.tsx`):** Loads via `useStitchQuery(stitchId)` + `useBlueprintQuery(stitch.blueprintId)`, shows read-only Blueprint header badge, and reuses `StitchBindingFields` for editing all tenant fields + `Active` / `Paused` status toggle.

### 7.2 Detail Route & Full UI Ripple-Effect Checklist
- **Dashboard Route Migration (`@soopa/dashboard` — Implemented):**
  - Replaced `routes/_authenticated/tenant/ip/stitches/definitions/$workflowId.tsx` with `routes/_authenticated/tenant/ip/stitches/$stitchId.tsx` + `$stitchId.index.tsx` (`IpStitchDetailPage`).
  - Updated `IpNavigationPort` (`toStitchDetail(stitchId, opts)` replacing `toStitchDefinition(workflowId)`), `EntityRecordDetailPage.tsx`, and `StitchesTables.tsx`.
- **Full Affected UI Component List (Zero Leftover Legacy Fields):**
  - `IpStitchesPage.tsx`: remove `canonicalEventType.split('.')[0]` domain filter; filter by Blueprint category & `status` (`ALL | ACTIVE | DRAFT | PAUSED`); unify primary `"Create Stitch"` + secondary `"Field Mapper"` actions.
  - `StitchesTables.tsx`: replace `"Canonical Standard"` / `"Target Connection"` / raw `workflowId` columns with **Stitch Name**, **Blueprint + Lane Badge**, **Bound Connections** (`<ConnectorIcon>` chips grouped by slot), and **Status (`Active` / `Draft` / `Paused`)**.
  - `IpStitchDetailPage.tsx` (replacing `IpStitchDefinitionPage.tsx`): loads by `stitchId`, shows bound connections by slot, filter rules, mapping spec, and scoped execution runs.
  - `IpStitchFieldMapperPage.tsx`: deploy via `blueprintId="platform.entity_destination_sync"`, `sourceConnectionEntityId` / `sourceCanonicalType`, `bindings: { destination: [targetConnectionId] }`, `mappingSpecId`, and `config: { target_path }` (remove `useHandlersQuery` & `ip.deliver_mapped_record`).
  - `DeleteStitchDialog.tsx`, `VisualStitchPipeline.tsx`, `IpStitchRunPage.tsx`: replace `workflowId`/`canonicalEventType` labels with Blueprint name + bound connection labels.
  - `DispatchCanonicalEventSheet.tsx`: select by Stitch (`stitch_id`), letting the backend derive the event type automatically.
  - `IpConnectionDetailPage.tsx` / `ConnectionOverviewTab.tsx`: query `GET /ip/stitches?connection_id={id}` to show *"Used by N Stitches"* and surface clear `409 CONNECTION_IN_USE` guidance on delete attempts.
  - Data Layer & Testing: update `domain/stitch.ts`, `ports/stitch-repository.port.ts`, `adapters/http/{repositories,schemas,mappers}/stitch*`, `application/{use-stitch-queries,query-keys}.ts`, `testing/{seed-fixtures,in-memory-repositories}.ts`.

---

## 8. Phase 5 Architecture Evolution — Two-Primitive Enterprise Strategy `[PLANNED]`

> **Code Parity Note:** Everything in Sections 1–7 (Phases 1–4) is **implemented and verified in the codebase today**. This section defines the approved **Phase 5** design changes that eliminate Blueprint card explosion, remove `event: dict` / `HandlerPorts` / `WaitForGem` boilerplate from solution code, and enable enterprise-grade multi-tenant custom code without ever running `exec()` inside shared workers.

### 8.1 The Two-Primitive Platform Strategy

Every integration across every industry reduces to **two primitives** (never 10,000 global Blueprint cards and never an always-on container per tenant):

| Share of Flows | Primitive | How It Works |
|---|---|---|
| **~80%** (Entity → Destination, e.g., `TMS Vendor Invoice → QuickBooks Bill`) | **Declarative Entity Sync** (`platform.entity_destination_sync`) | Attached directly to the normalized Hub Entity or Replica stream. Uses `MappingSpec` (`DIRECT`, `CONSTANT`, `GEM_LOOKUP` with automatic `WaitForGem` parking, plus Phase 5 `REPLICA_LOOKUP` & `LOOKUP_TABLE`). **Zero custom code, 1 platform Blueprint.** |
| **~20%** (Custom rules, consolidation, multi-step Gear 2, bespoke APIs) | **Custom Code Flow** (Vertical Solutions or `platform.custom_function`) | Plain Python domain functions executed either as Git-managed vertical Solutions or as tenant-scoped `CustomFunction` versions running inside **isolated AWS Lambda** Firecracker microVMs. Whether authored via **Git (V1)** or an optional **Soopa UI Monaco editor (V2)**, the execution architecture is identical. |

**Why raw "DB text → in-process `exec()`" is explicitly prohibited:** Running arbitrary tenant Python inside a shared `unified-worker` violates multi-tenant isolation (exposing `os.environ`, DB pools, and KMS keys), creates noisy-neighbor OOM/crash blast radius, and fails SOC 2 / ISO 27001 / utility security audits. Instead, we preserve the **entity-attached multi-tenant UX** while enforcing **immutable versioned artifacts + AWS Lambda Firecracker isolation + capability-scoped callbacks**.

---

### 8.2 The 5 Concrete Design Changes (Phase 5)

#### Change 5.1 — Blueprint Catalog Scoping & Tenant Entitlements (Eliminate Card Explosion)
- **Current State:** `GET /ip/blueprints` returns all 8 registered `PUBLIC` Blueprints, including legacy sample/test handlers (`workflow.shopify_orders_to_sap`, `workflow.sync_alpha_to_sink`) and all vertical solutions regardless of tenant subscription.
- **Target Design:**
  - Add `BlueprintScope(StrEnum)` (`PLATFORM`, `VERTICAL_SOLUTION`, `TENANT_CUSTOM`) and optional `vertical_pack: str | None` onto `BlueprintManifest`.
  - Demote `workflow.shopify_orders_to_sap` and `workflow.sync_alpha_to_sink` from `PUBLIC` to `INTERNAL` / test-only fixtures.
  - Filter `GET /ip/blueprints` by tenant entitlements so every tenant sees only:
    1. **Entity → Destination Sync** (`platform.entity_destination_sync`),
    2. **Custom Code Flow** (`platform.custom_function`), and
    3. **Only Vertical Solutions enabled for that tenant** (e.g., Energy tenants see Energy; TMS tenants see TMS).

#### Change 5.2 — Entity-Attached Flows UX (`@soopa/ip-ui`)
- **Current State:** Operators create all Stitches from a single global Blueprint card picker.
- **Target Design:**
  - Add a **Flows** tab directly inside each Hub Entity detail view (e.g., open `TMS Vendor Invoice` → **"Add Flow"** → choose *Declarative Entity Sync* or *Custom Code Flow*, pre-bound to that entity).
  - Keep the top-level **Stitches** page as the tenant's operational list of active flows plus the entry point for non-entity flows (Gear 2 Commands / Schedules).

#### Change 5.3 — Plain-Function Developer Contract & Engine Pre-Resolution (Zero `event`, `HandlerPorts`, or `WaitForGem` Boilerplate)
- **Current State:** `IpHandlerBinding = Callable[[JsonDict, HandlerPorts], HandlerReturnValue]` requires adapter lambdas to unpack raw `event` dicts, resolve `ports.bindings.connection_id(...)`, look up GEM IDs, and explicitly return `WaitForGem(...)`.
- **Target Design:**
  - Introduce a **Declarative Binding & Parameter Injection wrapper** in `IpHandlerRegistry` (and the Lambda invocation shim) so solution developers write **plain Python domain functions** with zero framework parameter bags:
    1. Engine deserializes the incoming payload into the declared typed domain model (`VendorAccount`, `VendorInvoice`, `MdmExtractCommand`).
    2. Engine **pre-resolves declared GEM dependencies** before invoking the function — if a parent entity (e.g., `qb_vendor_id`) is not yet in GEM, **the engine automatically parks the run via `WaitForGem`** and resumes it when the parent syncs. Solution code never writes `WaitForGem` for standard parent-child dependencies.
    3. Engine **pre-resolves declared Replica / Config lookups** (e.g., `qb_accounts`) and injects scoped destination clients (`qb: QuickBooks`, `mdm_kafka: KafkaProducer`).
    4. Engine **auto-links** the returned destination external ID back into GEM when declared.

```python
# Target Phase 5 developer experience — plain Python, zero event dict, zero HandlerPorts, zero WaitForGem:
def sync_vendor_to_qb(vendor: VendorAccount, qb: QuickBooks) -> str:
    return qb.upsert_vendor(
        name=vendor.company_name,
        tax_id=vendor.tax_id,
        email=vendor.ap_email,
    )

def sync_invoice_to_qb_bill(
    invoice: VendorInvoice,
    qb_vendor_id: str,                 # Pre-resolved from GEM by engine (auto-parks via WaitForGem if missing)
    qb_accounts: dict[str, str],       # Pre-resolved from qb_accounts replica + tenant charge-code map
    qb: QuickBooks,
) -> str:
    lines = [
        {"account_id": qb_accounts[item.charge_code], "amount": item.amount, "desc": item.description}
        for item in invoice.line_items
    ]
    return qb.upsert_bill(vendor_id=qb_vendor_id, doc_number=invoice.number, lines=lines)
```

*(Energy Gear 2 follows the exact same plain-function rule: `mdm_hes_extract(cmd, ...)` fans out daily slices across bound HES systems, and `deliver_batch_to_mdm(batch, mdm_kafka)` streams each normalized S3 batch immediately to MDM — or a customer-specific function can aggregate slices in `replicas` before emitting a single consolidated file.)*

#### Change 5.4 — Declarative Replica & Config Lookups in `MappingSpec` (100% Zero-Code Line-Item Mapping)
- **Current State:** `MappingSpec` ([mapping_spec.py](../packages/ip/src/ip/engine/domain/mapping/mapping_spec.py)) already supports `DIRECT`, `CONSTANT`, `IGNORE`, and `GEM_LOOKUP` (with automatic `WaitForGem` parking in `platform.entity_destination_sync`).
- **Target Design:** Extend `MappingRuleType` with:
  1. `REPLICA_LOOKUP` — resolves a field against a tenant L2 replica stream (e.g., `qb_accounts` by account name).
  2. `LOOKUP_TABLE` — translates source enum/code values via tenant Stitch config (e.g., TMS `charge_code` `FUEL_SURCHARGE` → `"Fuel Costs"`), composable with `REPLICA_LOOKUP` and array/line-item projection.
- **Result:** Standard **TMS Vendor Invoice → QuickBooks Bill** (including Vendor GEM dependency + line-item Account mapping) requires **zero custom code**.

#### Change 5.5 — Tenant-Scoped `CustomFunction` & Isolated AWS Lambda Runtime
- **Control Plane Aggregate (`ip.custom_functions` & `ip.custom_function_versions`):**
  - Tenant-owned (`tenant_id`, optional `entity_type` attachment, `name`, `description`, `declared_inputs`, `connection_slots`).
  - Immutable content-addressed versions (`version_number`, `sha256`, `runtime`, `execution_target_arn`, optional `source_code`, `author`, `changelog`, `status: DRAFT | PUBLISHED | ARCHIVED`), replicated to Data Plane via existing `config_sync`.
  - Supports **1-click rollback** to any prior version and dry-run testing against sample normalized entity records before publishing.
- **Single Platform Adapter (`platform.custom_function` + `FunctionRuntimePort`):**
  - `AwsLambdaFunctionRuntimeAdapter` (Production): invokes the versioned AWS Lambda ARN (Firecracker microVM isolation, strict CPU/memory/timeout limits, \$0 idle cost).
  - `LocalProcessFunctionRuntimeAdapter` (Local Dev / Testing): fast local execution with the exact same contract.
- **Scoped Runtime Callback API (`/internal/ip/runtime-callbacks/*`):**
  - Thin internal HTTP endpoints on `unified-api` authenticated by a short-lived, single-tenant, capability-scoped JWT issued per run.
  - Backed directly by existing `HandlerPorts` (`deliver`, `gem`, `replicas`, `blobs`, `jobs`, `notify`) so sandboxed tenant code has **zero DB credentials, zero AWS/KMS keys, and zero cross-tenant access**.
  - **V1 vs. V2 Authoring Parity:** V1 deploys versioned Lambdas from Git/CI; V2 can layer a Monaco code editor in Soopa's UI on top of the exact same `CustomFunctionVersion` + Lambda deployment pipeline with zero runtime rewrite.

---

## 9. Phased Clean V1 Rollout & PR Separation

### PR / Deployment Topology
- **Phases 1–4 App & UI PRs (No Infra PR Required):** Already implemented and verified against `ruff`, `mypy`, `tach check`, `pytest`, `tsc --noEmit`, `oxlint`, `tsup build`, and `vitest run`.
- **Phase 5A & 5B App/UI PRs (No Infra PR Required):** Blueprint scoping cleanup, Entity-Attached Flows UI, Plain-Function Pre-Resolution, and `MappingSpec` `REPLICA_LOOKUP` / `LOOKUP_TABLE`.
- **Phase 5C Stateful Infra PR (`provision-infra.yml`, Expand-and-Contract):** Required **before** Phase 5C App PR consumes Lambda invocation IAM permissions / execution role outputs.
- **Phase 6 Follow-Up PR:** Gear 2 Multi-Transport Pickup Channels (SFTP/Kafka ingestion) + external `S3Connector` + `s3_for`.

### Execution Phases
1. **Phase 1 — Domain, Migrations, Repositories & Config Sync (`✅ IMPLEMENTED & VERIFIED`):**
   - Pure domain `BlueprintManifest` (`blueprint.py`), `Stitch` (`StitchStatus`, `bindings`, `config`, normalized source entity columns), `IpErrorCode` taxonomy, and `BlueprintRegistryPort`.
   - Amended `0001_initial_global_schema.py` (`ip.stitch_connection_bindings` with composite cross-tenant FKs, `ip.stitches` cleanup), `0001_engine_core_schema.py` (`workflow_runs.context_metadata`), and `reconcile_schema_drift.py`.
   - Updated `SqlAlchemyStitchRepository` (`include_shared=False`, `selectinload`, `delete(stitch)` outbox drain, `list_by_connection_id`), `IP_REPLICATION_GRAPH`, `stitch_to_config_payload`, and `IpStitchCatalogSink` multi-route indexing.
   - Deleted `PLATFORM_TENANT_ID` shared stitches (`build_*_stitches`).
2. **Phase 2 — `orchestration` `context_metadata`, `HandlerPorts`, Gear 1 Generic Sync & Gear 2 Routing (`✅ IMPLEMENTED & VERIFIED`):**
   - Added domain-agnostic `context_metadata: JsonDict` across `orchestration` (`StartRunCommand` → `WorkflowRun` → `HandlerExecutionScope`) + child-job propagation.
   - Upgraded `HandlerPorts` (`StitchBindingsView` with `BoundConnection`, shared monotonic idempotency sequence, `http_for`/`sftp_for`/`kafka_for`, uniform `_execute_request()` guard, `WaitForGem`/`GemClient`/`DeliveryResult.connection_id` fixes).
   - Implemented `platform.entity_destination_sync` (deleting `ip.deliver_mapped_record`) with built-in `MappingSpec.project_with_gem` + `WaitForGem`, plus Tier-B replica-only event routing & replay/NOOP fallback.
   - Persisted real S3 L3 artifacts in `ProcessIntervalBatchUseCase`, wired `IpEventType.INTERVAL_BATCH_PROCESSED` in `IpOrchestratorRouteRegistry`, upgraded Energy/TMS Blueprints (`energy.mdm_hes_extract` dual-route streaming delivery, `INTERNAL` child handlers, registered vendor manifests).
3. **Phase 3 — Clean V1 Application Use Cases & API Routers (`✅ IMPLEMENTED & VERIFIED`):**
   - Added `blueprints_router.py` (`/ip/blueprints`), `hub_entities_router.py` (`GET /ip/entities`), and exposed `CatalogApp.role`.
   - Deleted `handlers_router.py`, `/ip/stitches/definitions`, and `PATCH /ip/stitches/{id}/state`.
   - Refactored `RegisterStitchUseCase`, `UpdateStitchUseCase`, `DeleteStitchUseCase`, `DeleteConnectionUseCase` (`409 CONNECTION_IN_USE`), and `stitches_router.py` (`ConfigDict(extra="forbid")`, `422 BLUEPRINT_IMMUTABLE`).
   - Verified with `ruff`, `mypy`, `tach check`, and `pytest` (unit + PostgreSQL Narrow Integration tests).
4. **Phase 4 — Zero-Jargon Frontend (`@soopa/ip-ui` & `@soopa/dashboard`) (`✅ IMPLEMENTED & VERIFIED`):**
   - Updated TS domain/ports/HTTP/schemas/mappers/query keys/fakes.
   - Built Blueprint Catalog picker, shared `StitchBindingFields`, redesigned `CreateStitchPage` (`Save as Draft` / `Create & Activate`), `EditStitchPage`, `/tenant/ip/stitches/$stitchId` (`IpStitchDetailPage`), and updated all impacted Stitch/Connection/Mapper components.
   - Verified `tsc --noEmit`, `oxlint`, `tsup build`, and `vitest run` (26 files, 289 tests passing).
5. **Phase 5 — Two-Primitive Enterprise Evolution (`📋 PLANNED`):**
   - **Phase 5A (Catalog & UX Quick Win):** `BlueprintScope` + vertical-pack entitlement filtering, demote legacy sample Blueprints (`shopify_orders_to_sap`, `sync_alpha_to_sink`) to `INTERNAL`, and add Entity-Attached **Flows** tab on Hub Entity pages.
   - **Phase 5B (Zero-Boilerplate Engine & Mapper):** Plain-function declarative pre-resolution wrapper (removing `event: dict`, `HandlerPorts`, and manual `WaitForGem` from solution code) + `MappingSpec` `REPLICA_LOOKUP` & `LOOKUP_TABLE` primitives.
   - **Phase 5C (Isolated Tenant Custom Functions):** `CustomFunction` / `CustomFunctionVersion` Control Plane aggregate + `config_sync`, `platform.custom_function` + `FunctionRuntimePort` (`AwsLambdaFunctionRuntimeAdapter` + local adapter), and short-lived single-tenant `/internal/ip/runtime-callbacks/*` proxy (with preceding Stateful Infra PR for Lambda IAM outputs).
6. **Phase 6 — Gear 2 Multi-Transport Pickup Channels & Tenant S3 Connector (`📋 PLANNED FOLLOW-UP`):**
   - Add lane-aware SFTP/Kafka ingestion routing into `BufferRawIntervalBatchUseCase`.
   - Implement `S3Connector` (`EngineConnectorId.S3`), `large_batch_threshold_mb` claim-check delivery, and `HandlerPorts.s3_for(connection_id)`.
