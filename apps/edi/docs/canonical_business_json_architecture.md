# Gold-Standard Architecture — Canonical Business JSON & Dual-Table EDI Pipeline

> **Status**: Architecture Design (Clean V1 — zero legacy shims)  
> **Scope**: `apps/edi/packages/edi` (Domain, Application Use Cases, Bots Facade Boundary, Data Plane `edi_json` & `business_json`, Orchestrator, Compute & Delivery Workers), Control Plane (`InboundRoute` / `REPLICATION_GRAPH`), `core/platform/apps/unified-api` (`edi` HTTP routers & `error_mapper`), and `apps/edi/packages/ui` (`EdiToolPage`, `TransactionDetailPage`, `InboundRouteFormPage`)  
> **Core Directive**: Architect the platform around typed **Canonical Business JSON** stored in a dedicated generic **`business_json`** table, retain lossless **Bots Segment AST (`EDI JSON`)** in **`edi_json`** (`1 row = 1 ST/UNH`), keep **`unified-api` strictly validation + persistence only** (zero transformation inside HTTP handlers), execute **all transformations asynchronously inside `edi-compute-worker`**, enforce strict **`1 row = 1 doc`** across both tables (`doc_index`), and default **Webhook / ERP deliveries** to **EDI JSON** for now via `InboundRoute.webhook_payload_format`.

---

## 1. Architectural Vision & Guiding Decisions

| Table / Artifact | Representation | Invariant & Cardinality | Purpose |
| :--- | :--- | :--- | :--- |
| **`edi_messages`** | Raw X12 / EDIFACT (`ISA...~`, `UNB...`) | `edi_data` or `storage_uri` non-null; 1 row per interchange/transmission | Partner wire transport (`AS2`, `SFTP`), compliance archive, `Raw EDI` tab, Raw `Edit & Replay` |
| **`edi_json`** | Bots Segment AST (**EDI JSON**: `B2`, `loop_S5`, `G6201`) | `payload IS NOT NULL OR storage_uri IS NOT NULL`; **strictly `1 row = 1 ST/UNH`** (`doc_index`) | Lossless Bots syntax AST, `EdiDocumentViewer`, **active Webhook / ERP payload today**, `EDI JSON` outbound/tool support |
| **`business_json`** | Canonical Business JSON (`shipment_id`, `stops[]`, `line_items[]`) | `payload IS NOT NULL OR storage_uri IS NOT NULL`; **strictly `1 row = 1 business doc`** (`doc_index`; generic JSONB for all doc types — never per-entity tables) | Primary Clean V1 Business JSON contract for Outbound API, Inbound projections, UI `Business JSON` inspection, and future webhooks |

### Seven Non-Negotiable Architectural Rules

1. **Generic `business_json` Table — Never Separate Tables per Entity Type**: Never create separate PostgreSQL tables per EDI transaction (`load_tenders_204`, `invoices_210`, `orders_850`). X12/EDIFACT defines 300+ transaction sets; `business_json` stores typed JSONB documents discriminated by `document_type` + `schema_version` + `transaction_type` + `standard`, with searchable fields indexed in a GIN `business_metadata` JSONB column.
2. **Enforce `1 row = 1 doc` Across Both Tables (`doc_index`)**: Add `doc_index` (`NOT NULL DEFAULT 0`) to `edi_json` alongside `business_json` and eliminate legacy single-row `list[JsonDict]` storage for outbound batches. Both tables keep strict `CHECK (payload IS NOT NULL OR storage_uri IS NOT NULL)` constraints — zero relaxed checks and zero multi-format columns mixed into `edi_json`.
3. **Zero Transformation in `unified-api` (`edi-compute-worker` Owns All Transforms)**: `POST /api/v1/edi_json` and `ModifyAndReplayUseCase` validate schema + partner routing, persist rows (`status = RECEIVED`), append Outbox events, and return `202 Accepted` (`422` immediately on invalid Canonical Business JSON). All format transformations run asynchronously in `edi-compute-worker`.
4. **Bots Remains 100% Protocol-Pure**: [`apps/edi/packages/edi/src/edi/core/bots/`](../packages/edi/src/edi/core/bots/) registers only `x12` and `edifact` parsers/writers ([`parsers/__init__.py`](../packages/edi/src/edi/core/bots/domain/parsers/__init__.py)). Bots grammars MUST never import or know about `business_json` schemas.
5. **Pure Domain Mappers (`domain/canonical/`) & Explicit Union Results**: Canonical schemas and bidirectional mappers live in pure Python (`@dataclass(frozen=True, kw_only=True)`, `Result[CanonicalMappedDocument | MapperNotRegistered, CanonicalMappingError]`), honoring repo root [`/tach.toml`](../../../tach.toml) (`edi.domain` → `seedwork` / pure domain deps only), using zero `Any` / `# type: ignore` / `getattr()`, and avoiding `seedwork`'s `Result.ok(None).unwrap()` trap.
6. **Zero Silent Data Loss (`extensions`)**: Every canonical schema carries an `extensions` preserve bag and keeps original qualifier codes alongside readable enum names so `edi_json <-> business_json` round-trips losslessly.
7. **Bounded-Context Ownership (`InboundRoute` vs `ucp.webhooks`)**: Global `webhooks` (`ucp.webhooks`) is owned by UCP and replicated read-only into `edi`. Placing `webhook_payload_format` (`EDI_JSON` | `BUSINESS_JSON`, default `EDI_JSON`) on EDI-owned **`InboundRoute`** keeps `ucp` 100% decoupled from EDI payload semantics.

---

## 2. End-to-End System Topology & Data Flow

```mermaid
flowchart TB
    subgraph Inbound["Inbound Pipeline (AS2/SFTP -> Compute Worker -> Orchestrator -> Delivery Worker)"]
        W1["Raw EDI (AS2 / SFTP)<br/>Validate & Save edi_messages"] --> B1["ComputeTransformUseCase<br/>Bots edi_to_json()"]
        B1 --> AST["Save edi_json (PARSED)<br/>1 row = 1 ST/UNH (doc_index)"]
        B1 --> M1["CanonicalMapperRegistry<br/>map_to_business_json()"]
        M1 -->|Mapped| BIZ["Save business_json (PARSED)<br/>1 row = 1 doc (doc_index)"]
        M1 -->|CanonicalMappingError| BIZ_ERR["Save business_json (FAILED)<br/>edi_json remains PARSED"]
        AST --> ORCH["PipelineLifecycleUseCase<br/>Classify accounts -> sync both tables"]
        BIZ --> ORCH
        ORCH --> R1["DeliveryRouterUseCase<br/>Reads InboundRoute.webhook_payload_format"]
        R1 --> D1{"WebhookPayloadSelector<br/>(Default now: EDI_JSON)"}
        D1 -->|EDI_JSON| WH1["EdiWebhookPayload<br/>transactions = edi_json payloads"]
        D1 -->|BUSINESS_JSON| WH2["EdiWebhookPayload<br/>transactions = business_json payloads<br/>(Fail closed if FAILED/missing)"]
    end

    subgraph Outbound["Outbound Pipeline (unified-api Validate & Save -> Orchestrator -> Compute Worker)"]
        API["POST /api/v1/edi_json<br/>(Accepts Business JSON or EDI JSON)"] --> P1{"ProcessApiEdiJsonUseCase<br/>(Validate & Save ONLY)"}
        P1 -->|"BUSINESS_JSON (ok -> 202 / schema err -> 422)"| SB["Fan out 1 row/doc -> business_json (RECEIVED)<br/>Emit TRANSFORMATION_REQUESTED (source_format=BUSINESS_JSON)"]
        P1 -->|"EDI_JSON (ok -> 202 / bad -> 400)"| SE["Fan out 1 row/doc -> edi_json (RECEIVED)<br/>Emit TRANSFORMATION_REQUESTED (source_format=EDI_JSON)"]
        SB --> DIS["DispatchOutboundTransformUseCase<br/>Resolve partner/route -> COMPUTE_TRANSFORMATION_COMMAND"]
        SE --> DIS
        DIS --> CW["ComputeOutboundTransformUseCase<br/>(edi-compute-worker)"]
        CW -->|"source_format = BUSINESS_JSON"| GEN1["to_bots_ast() -> save edi_json (PARSED)<br/>json_to_edi() -> save edi_messages -> TRANSFORMATION_SUCCESSFUL"]
        CW -->|"source_format = EDI_JSON"| GEN2["json_to_edi() -> save edi_messages<br/>map_to_business_json() -> save business_json -> TRANSFORMATION_SUCCESSFUL"]
        GEN1 --> PLC["PipelineLifecycleUseCase<br/>Sync TRANSFORMED on both tables -> DELIVERY_REQUESTED"]
        GEN2 --> PLC
    end
```

---

## 3. Data Entities & Relationships (`erDiagram`)

```mermaid
erDiagram
    EDI_MESSAGE ||--o{ EDI_JSON : "trace_id (1 row per ST/UNH)"
    EDI_MESSAGE ||--o{ BUSINESS_JSON : "trace_id (1 row per business doc)"
    INBOUND_ROUTE ||--o| WEBHOOK : "routes inbound WEBHOOK deliveries"
    OUTBOUND_ROUTE }o--o| EDI_ENVELOPE : "optionally binds outbound headers"

    EDI_MESSAGE {
        string id PK
        string trace_id
        string direction
        string format_standard
        string transaction_type
        string status
        text edi_data
    }

    EDI_JSON {
        string id PK
        string trace_id
        string direction
        int doc_index "0-based transaction index (NOT NULL DEFAULT 0)"
        string transaction_type
        string standard
        jsonb payload "Bots AST (NOT NULL unless storage_uri set)"
        jsonb business_metadata
        string storage_uri
        string status
    }

    BUSINESS_JSON {
        string id PK
        string trace_id
        string direction
        int doc_index "0-based transaction index (NOT NULL DEFAULT 0)"
        string document_type "e.g. load_tender"
        string schema_version "e.g. 1.0"
        string transaction_type "e.g. 204 | 850 | ORDERS"
        string standard "x12 | edifact"
        jsonb payload "Canonical Business JSON (NOT NULL unless storage_uri set)"
        jsonb business_metadata
        string storage_uri
        string status
    }

    INBOUND_ROUTE {
        string id PK
        string trading_partner_id
        string connection_type "AS2 | SFTP | WEBHOOK | API | UNKNOWN"
        string webhook_id
        string webhook_payload_format "EDI_JSON (default) | BUSINESS_JSON"
        string functional_ack_mode
    }

    WEBHOOK {
        string id PK
        string url "Replicated read-only from ucp.webhooks"
    }
```

---

## 4. Canonical Domain Model & Package Layout (Hexagonal / DDD)

Following repo root [`/tach.toml`](../../../tach.toml) module boundaries (`edi.domain` pure; `edi.application`, `edi.core`, and `edi.adapters` depend cleanly on `edi.domain` and `edi.ports`):

```text
apps/edi/packages/edi/src/edi/
├── domain/
│   ├── constants.py                 # Add EdiIdPrefix.BUSINESS_JSON = "edi_biz_json"
│   ├── routing/
│   │   ├── enums.py                 # Add WebhookPayloadFormat (EDI_JSON | BUSINESS_JSON)
│   │   └── inbound_route.py         # Add webhook_payload_format: WebhookPayloadFormat = EDI_JSON
│   ├── transaction/
│   │   ├── enums.py                 # Add OutboundPayloadFormat (EDI_JSON | BUSINESS_JSON)
│   │   │                            # Add EditReplayPayloadFormat (RAW_EDI | EDI_JSON | BUSINESS_JSON)
│   │   ├── events.py                # TransformRequestedEvent(+source_format), ComputeCommand(+source_format)
│   │   ├── edi_json.py              # Existing EdiJson aggregate (+ doc_index, request_transformation(source_format))
│   │   └── business_json.py         # New BusinessJson aggregate (Canonical Business JSON + clone/event helpers)
│   └── canonical/
│       ├── __init__.py
│       ├── outcome.py               # CanonicalMappedDocument, MapperNotRegistered, CanonicalMappingError
│       ├── envelope.py              # Party, Address, Reference, ScheduleWindow, WeightQuantity
│       ├── registry.py              # CanonicalDocumentMapper (Protocol) & CanonicalMapperRegistry
│       ├── format_detector.py       # Pure detector (BUSINESS_JSON vs EDI_JSON) + batch normalization
│       ├── schemas/
│       │   ├── load_tender_204.py   # LoadTender204, Stop204, CommodityLine204
│       │   ├── freight_invoice_210.py
│       │   ├── shipment_status_214.py
│       │   ├── load_tender_response_990.py
│       │   ├── purchase_order.py    # PurchaseOrder (X12 850 / EDIFACT ORDERS)
│       │   ├── order_response.py    # OrderResponse (X12 855 / EDIFACT ORDRSP)
│       │   ├── ship_notice.py       # ShipNotice (X12 856 / EDIFACT DESADV)
│       │   ├── commercial_invoice.py # CommercialInvoice (X12 810 / EDIFACT INVOIC)
│       │   └── functional_ack.py    # FunctionalAck (X12 997 / 999 / EDIFACT CONTRL)
│       └── mappers/
│           ├── x12_204.py           # Bidirectional X12 204 EDI AST <-> LoadTender204 mapper
│           ├── x12_210.py
│           ├── x12_850.py
│           ├── edifact_orders.py
│           └── ...
├── ports/outbound/
│   └── business_json_repository.py  # BusinessJsonRepositoryPort (bound onto DataPlaneUnitOfWorkPort.business_jsons)
├── adapters/outbound/database/
│   ├── models/data_plane.py         # BusinessJson ORM (+ doc_index on EdiJson)
│   └── data_plane/
│       └── business_json_repository.py  # Explicit dot-mapped SQLAlchemy repository + S3 hydration
└── core/pipeline/
    ├── metadata_extractor.py        # Add MetadataExtractorService.extract_from_business_json(...)
    ├── transaction_type_resolver.py # Resolve (standard, transaction_type) for Business JSON too
    └── delivery/
        ├── base.py                  # Pass ExecuteDeliveryCommand / DeliveryOptions cleanly
        ├── webhook.py               # WebhookDeliveryStrategy (injects WebhookPayloadSelector)
        └── webhook_payload_selector.py  # Selects edi_jsons (EDI_JSON) vs business_jsons (BUSINESS_JSON)
```

### 4.1 Priority Document Coverage Matrix & Shared-Schema Disambiguation

Shared cross-standard schemas (`PurchaseOrder`, `ShipNotice`, etc.) MUST explicitly declare both `"transaction_type"` (`"850"` vs `"ORDERS"`) and `"standard"` (`"x12"` vs `"edifact"`). `CanonicalMapperRegistry` registers mappers keyed strictly by **`(standard, transaction_type)`** AND validates `(document_type, standard) -> transaction_type` compatibility on ingest, so `TransactionTypeResolver` resolves `"PurchaseOrder"` deterministically (`"850"` for `x12`, `"ORDERS"` for `edifact`):

| Standard (`EdiStandard`) | `transaction_type` | `document_type` | Canonical Schema | Primary Business Role |
| :--- | :--- | :--- | :--- | :--- |
| `x12` | `204` | `load_tender` | `LoadTender204` | Motor Carrier Load Tender |
| `x12` | `990` | `load_tender_response` | `LoadTenderResponse990` | Response to a Load Tender (Accept / Decline) |
| `x12` | `214` | `shipment_status` | `ShipmentStatus214` | Transportation Carrier Shipment Status |
| `x12` | `210` | `freight_invoice` | `FreightInvoice210` | Motor Carrier Freight Details & Invoice |
| `x12` / `edifact` | `850` / `ORDERS` | `purchase_order` | `PurchaseOrder` | Purchase Order |
| `x12` / `edifact` | `855` / `ORDRSP` | `order_response` | `OrderResponse` | Purchase Order Acknowledgment |
| `x12` / `edifact` | `856` / `DESADV` | `ship_notice` | `ShipNotice` | Advance Ship Notice |
| `x12` / `edifact` | `810` / `INVOIC` | `commercial_invoice` | `CommercialInvoice` | Commercial Invoice |
| `x12` / `edifact` | `997` / `999` / `CONTRL` | `functional_ack` | `FunctionalAck` | Functional Acknowledgment |

> **Unregistered Mapper Fallback Invariant**: When a valid EDI transaction set has no registered canonical mapper (e.g., X12 `820`), `CanonicalMapperRegistry.map_to_business_json(...)` returns `Result.ok(MapperNotRegistered(...))` (never `Result.ok(None)`). Only `edi_json` is persisted (`business_json` has `0` rows), preserving 100% transaction coverage.

### 4.2 `BusinessJsonRepositoryPort` & `MetadataExtractorService`

- **`BusinessJsonRepositoryPort`** (`ports/outbound/business_json_repository.py`, exposed as `uow.business_jsons` on `DataPlaneUnitOfWorkPort`) provides exact parity with `EdiJsonRepositoryPort`:
  - `save(record: BusinessJson) -> Sequence[EventEnvelope]` *(drains aggregate domain events to outbox, matching `EdiJsonRepositoryPort.save`)*
  - `get_by_id(tenant_id: str, business_json_id: str) -> BusinessJson | None`
  - `get_by_trace_id(trace_id: str, tenant_id: str | None = None) -> list[BusinessJson]` *(always ordered by `doc_index ASC`)*
  - `get_by_idempotency_key(tenant_id: str, idempotency_key: str) -> BusinessJson | None`
  - `update_routing_metadata(trace_id: str, *, partner_account_id: str | None = None, account_id: str | None = None, account_name: str | None = None, trading_partner_id: str | None = None, standard: str | None = None, doc_index: int | None = None) -> None` *(updates single `doc_index` when provided for inbound per-transaction classification, or all `trace_id` rows when `doc_index is None`)*
  - `update_status(trace_id: str, status: MessageStatus, *, status_message: str | None = None, error_code: str | None = None, error_details: JsonDict | None = None) -> None`
  - `delete_older_than(tenant_id: str, cutoff: datetime, *, limit: int) -> int` *(chunked deletion helper for retention cron jobs)*
- **Unified Search Metadata Extraction (`MetadataExtractorService`)**: `MetadataExtractorService.extract(...)` (`core/pipeline/metadata_extractor.py`) uses Bots JSONPath expressions (`EXTRACTOR_CONFIG` in `domain/metadata/extractors.py`) and returns `{}` for Business JSON. Extend `MetadataExtractorService` with `extract_from_business_json(canonical_doc)` (delegating to canonical mappers' explicit `extract_search_metadata()` method) producing normalized keys (`shipment_id`, `po_number`, `invoice_number`, etc.) identical to Bots extraction so `business_metadata` GIN queries, `EdiEnvelope` token resolution, and UI metadata badges behave identically for both tables.

---

## 5. Canonical Business JSON Schema Design (Concrete `204` Example)

Canonical payloads use `snake_case` domain keys, ISO-8601 dates/times, readable enums alongside qualifier codes (`code` + `type`), typed numeric quantities, required header metadata (`schema_version`, `document_type`, `transaction_type`, `standard`), and an `extensions` bag for non-standard partner segments.

### 5.1 Protocol EDI JSON (`edi_json.payload` — Active Webhook Default)

```json
{
  "B2": { "B202": "TOHL", "B204": "30773883", "B206": "PP" },
  "B2A": { "B2A01": "00", "B2A02": "LT" },
  "N9": [{ "N901": "F9", "N902": "030773883" }],
  "K1": [{ "K101": "Load has draught" }],
  "loop_S5": [
    {
      "S5": { "S501": "1", "S502": "CL", "S503": "41524", "S504": "L" },
      "G62": [{ "G6201": "69", "G6202": "20260215", "G6204": "1100", "G6205": "LT" }],
      "loop_N1": [
        {
          "N1": { "N101": "SF", "N102": "BRWY-- St. Louis", "N103": "92", "N104": "STL" },
          "N3": [{ "N301": "2814 S SECOND ST" }],
          "N4": { "N401": "ST LOUIS", "N402": "MO", "N403": "63118" }
        }
      ]
    }
  ]
}
```

### 5.2 Canonical Business JSON (`business_json.payload`)

```json
{
  "schema_version": "1.0",
  "document_type": "load_tender",
  "transaction_type": "204",
  "standard": "x12",
  "standard_version": "004010",
  "shipment_id": "30773883",
  "carrier_scac": "TOHL",
  "purpose": "ORIGINAL",
  "application_type": "LOAD_TENDER",
  "payment_method": "PREPAID",
  "references": [
    { "type": "FREIGHT_FORWARDER_REF", "code": "F9", "value": "030773883" }
  ],
  "notes": [
    { "source": "K1", "text": "Load has draught" }
  ],
  "parties": [],
  "stops": [
    {
      "sequence": 1,
      "stop_type": "COMPLETE_LOAD",
      "weight": { "value": 41524.0, "unit": "LB" },
      "schedules": [
        {
          "event": "SCHEDULED_PICKUP",
          "date": "2026-02-15",
          "time": "11:00",
          "timezone": "LT"
        }
      ],
      "location": {
        "role": "SHIP_FROM",
        "name": "BRWY-- St. Louis",
        "location_code": { "qualifier": "92", "value": "STL" },
        "address": {
          "lines": ["2814 S SECOND ST"],
          "city": "ST LOUIS",
          "state": "MO",
          "postal_code": "63118"
        }
      },
      "commodities": []
    }
  ],
  "totals": {},
  "extensions": {}
}
```

### 5.3 Domain Contract Rules for All Schemas

- **Frozen Value Objects & Explicit Mappers**: Defined as `@dataclass(frozen=True, kw_only=True)` in `domain/canonical/schemas/` with explicit `.to_dict()` / `.from_dict()` methods via dot notation — zero `dataclasses.fields()`, `getattr()`, `typing.Any`, or `# type: ignore`.
- **Synthetic Field Discipline**: [`ComputeTransformUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/compute_transform_use_case.py#L201) injects `json_dict["transaction_type"] = txn_type` into `EdiJson.payload`. Canonical mappers ignore synthetic `"transaction_type"` when reading `edi_json` (carrying `"transaction_type"` natively on `BusinessJson`) and emit pure Bots AST dicts on `to_bots_ast()`.

---

## 6. Inbound, Outbound, Orchestrator, Replay & Delivery Contracts

### 6.1 Inbound Transform ([`ComputeTransformUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/compute_transform_use_case.py))

```mermaid
sequenceDiagram
    autonumber
    participant CW as "Compute Worker"
    participant Bots as "Bots Facade (edi_to_json)"
    participant Map as "CanonicalMapperRegistry"
    participant DB as "Tenant DB (edi_json + business_json)"
    participant Outbox as "Outbox (pubsub db://)"

    CW->>Bots: transform_edi_to_json(raw_edi, standard, tx_type)
    Bots-->>CW: list[ParsedEdiMessage] (Bots AST dict)
    loop For each ST / UNH transaction (doc_index = 0..N-1)
        CW->>DB: Add edi_json row (doc_index, status=PARSED)
        CW->>Map: map_to_business_json(standard, tx_type, ast_dict)
        alt CanonicalMappedDocument
            Map-->>CW: Result.ok(CanonicalMappedDocument)
            CW->>CW: MetadataExtractorService.extract_from_business_json()
            CW->>DB: Add business_json row (doc_index, status=PARSED)
        else MapperNotRegistered
            Map-->>CW: Result.ok(MapperNotRegistered)
            Note over CW,DB: Save 0 business_json rows (unsupported doc type)
        else CanonicalMappingError
            Map-->>CW: Result.fail(CanonicalMappingError)
            CW->>DB: Add business_json row (doc_index, status=FAILED, error_code=CANONICAL_SCHEMA_INVALID)
        end
    end
    CW->>DB: Commit atomic UoW
    CW->>Outbox: TRANSFORMATION_SUCCESSFUL (same DB transaction)
```

**Canonical Failure Isolation Policy on Inbound**:
- If Bots succeeds but a registered canonical mapper returns `CanonicalMappingError`, `ComputeTransformUseCase` logs `logger.error(...)`, persists `edi_json` as `MessageStatus.PARSED`, and persists the matching `business_json` row with `status = MessageStatus.FAILED`, `error_code = EdiErrorCode.CANONICAL_SCHEMA_INVALID`, and structured `error_details`.
- Because `InboundRoute` selection happens downstream in `DeliveryRouterUseCase`, routes configured with **`EDI_JSON`** deliver normally (`DELIVERED` on `edi_json`, keeping the failed `business_json` diagnostic visible in transaction details), whereas routes configured with **`BUSINESS_JSON`** fail closed in `DeliveryRouterUseCase` / `WebhookDeliveryStrategy` with `TerminalDeliveryError(code=EdiErrorCode.CANONICAL_PAYLOAD_MISSING)`.

### 6.2 Outbound API Ingestion (`POST /api/v1/edi_json` → [`ProcessApiEdiJsonUseCase`](../packages/edi/src/edi/application/use_cases/process_api_edi_json_use_case.py))

**Strict API Rule**: `unified-api` performs **validation + metadata extraction + persistence ONLY** — zero transformations execute inside HTTP handlers!

1. **`ErrorMapper` (`error_mapper.py`)**: Add `EdiErrorCode.CANONICAL_SCHEMA_INVALID` to `_UNPROCESSABLE_CODES` in [`error_mapper.py`](../../../core/platform/apps/unified-api/src/unified_api/adapters/inbound/http/edi/error_mapper.py) so canonical schema errors return **HTTP `422 Unprocessable Entity`** immediately (while invalid routing/partner/structural errors continue returning `400`/`404`).
2. **`OutboundMessageRequest`** (`unified_api/.../dtos/edi_json.py`) accepts optional `payload_format: OutboundPayloadFormat | None = None` (`EDI_JSON` | `BUSINESS_JSON`), supporting either a single JSON object (`dict`) or batch array (`list[JsonDict]`):
   - **Idempotency**: When `command.idempotency_key` is present, check **both** `uow.edi_jsons.get_edi_json_by_idempotency_key` and `uow.business_jsons.get_by_idempotency_key`, returning existing `trace_id` on hit.
   - **Routing Validation**: Validate `account_id`, active `PartnerAccount`, and active `TradingPartner` upfront (`_resolve_target_routing`).
   - **Strict `1 row = 1 doc` Fan-Out (Both Formats)**: Normalize single-item `dict` into `[payload]` and fan out any batch `list[JsonDict]` into `N` rows (`doc_index = 0..N-1`, sharing `trace_id`, recording `_routing = {"trading_partner_id": ...}` inside `business_metadata` on each row):
     - **If `BUSINESS_JSON`** (explicit or detected via `schema_version` + `document_type`):
       - Synchronously validate every document via `CanonicalMapperRegistry.validate_business_json(...)` (failing with `EdiErrorCode.CANONICAL_SCHEMA_INVALID` → **HTTP `422`** on error).
       - Resolve `transaction_type` via `TransactionTypeResolver` (`(standard, transaction_type)`) and extract searchable `business_metadata` via `MetadataExtractorService.extract_from_business_json(...)`.
       - Persist `N` **`BusinessJson`** rows (`doc_index = 0..N-1`, `status = MessageStatus.RECEIVED`, `payload NOT NULL`), emit `TRANSFORMATION_REQUESTED` with `source_format = OutboundPayloadFormat.BUSINESS_JSON` on row `0`, and return **`202 Accepted`**.
     - **If `EDI_JSON`** *(active caller/Postman path today)*:
       - Resolve `transaction_type` and extract `business_metadata` per document via `MetadataExtractorService.extract(...)`.
       - Persist `N` **`EdiJson`** rows (`doc_index = 0..N-1`, `status = MessageStatus.RECEIVED`, `payload NOT NULL`), emit `TRANSFORMATION_REQUESTED` with `source_format = OutboundPayloadFormat.EDI_JSON` on row `0`, and return **`202 Accepted`**.

### 6.3 Outbound Orchestration, Worker Transform & Lifecycle Sync

1. **End-to-End `source_format` Threading**:
   - Thread `source_format: OutboundPayloadFormat = OutboundPayloadFormat.EDI_JSON` cleanly through:
     `EdiRecordBase.request_transformation(..., source_format=...)` → `TransformRequestedEvent` payload → [`DispatchOutboundTransformUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/dispatch_outbound_transform_use_case.py) → `PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND` → `EdiComputeDispatcher._parse_outbound_command` → `ComputeOutboundTransformCommand` → [`ComputeOutboundTransformUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/compute_outbound_transform_use_case.py).
   - `DispatchOutboundTransformUseCase` loads ordered records from `uow.business_jsons.get_by_trace_id(trace_id)` when `source_format == BUSINESS_JSON` (or `uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id)` otherwise), so `_resolve_route_config` (`EdiEnvelope` resolution & partner routing via `business_metadata`) and `_resolve_transaction_type` operate transparently on either table.
2. **`ComputeOutboundTransformUseCase` (Worker-Only Dual Transform)**:
   - Always loads **all** ordered rows by `trace_id` (`doc_index = 0..N-1` — replacing legacy singular `uow.edi_jsons.get_edi_json(...)`):
   - **When `source_format == BUSINESS_JSON`**:
     1. Translates each `BusinessJson` row (`0..N-1`) via `CanonicalMapperRegistry.to_bots_ast(...)` (`Result.fail` emits `TRANSFORMATION_FAILED` directly via Outbox).
     2. Saves `N` resulting **`EdiJson`** rows (`doc_index = 0..N-1`, `status = MessageStatus.PARSED`) and updates `BusinessJson` status to `MessageStatus.PARSED`.
     3. Passes the ordered list `[row.payload for row in edi_jsons]` into `Bots json_to_edi()`, persists **`edi_messages`**, and emits **`TRANSFORMATION_SUCCESSFUL`** (with `direction="OUTBOUND"`, `source_format="BUSINESS_JSON"`, `trading_partner_id`, `standard`) to Outbox.
   - **When `source_format == EDI_JSON`**:
     1. Passes `[row.payload for row in edi_jsons]` to `Bots json_to_edi()` and saves **`edi_messages`**.
     2. Projects each `EdiJson` row (`0..N-1`) via `CanonicalMapperRegistry.map_to_business_json(...)`, persists mapped **`BusinessJson`** rows (`doc_index = 0..N-1`, `status = MessageStatus.PARSED`), and emits **`TRANSFORMATION_SUCCESSFUL`** to Outbox.
3. **[`PipelineLifecycleUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/pipeline_lifecycle_use_case.py) & `ClassifyInboundAccountsService` Dual-Table Sync**:
   - **Inbound `handle_transform_successful`**: Calls `ClassifyInboundAccountsService.classify_trace(...)`, which MUST update **both** `uow.edi_jsons.update_edi_json_routing_metadata(...)` AND `uow.business_jsons.update_routing_metadata(..., doc_index=doc_index)` (with `partner_account_id`, `account_id`, `account_name`) so downstream webhook builds have complete account context. Also updates non-failed `business_json` rows alongside `edi_json` to `MessageStatus.TRANSFORMED`.
   - **Outbound `handle_transform_successful`**: Updates routing metadata (`trading_partner_id`, `standard`) and `MessageStatus.TRANSFORMED` on **both** `edi_jsons` and `business_jsons`, then emits `DELIVERY_REQUESTED` via Outbox.
   - **`handle_transform_failed` / `handle_delivery_successful` / `handle_delivery_failed` / `DeliveryRouterUseCase`**: Update status (`TRANSFORMED`, `DELIVERED`, or `FAILED`) on **both** `edi_jsons` and `business_jsons` consistently (never overwriting an explicit `business_json` `CanonicalMappingError` `FAILED` row to `DELIVERED` if webhook delivered only `EDI_JSON`).

### 6.4 Webhook & ERP Delivery ([`DeliveryRouterUseCase`](../packages/edi/src/edi/application/use_cases/pipeline/delivery_router_use_case.py) → `edi-delivery-worker` → [`WebhookDeliveryStrategy`](../packages/edi/src/edi/core/pipeline/delivery/webhook.py))

1. **Enum & Domain Extension**: Add `WebhookPayloadFormat(StrEnum)` in [`edi/domain/routing/enums.py`](../packages/edi/src/edi/domain/routing/enums.py):
   ```python
   class WebhookPayloadFormat(StrEnum):
       EDI_JSON = "EDI_JSON"            # Active default for Webhook / ERP delivery today
       BUSINESS_JSON = "BUSINESS_JSON"  # Clean V1 Canonical Business JSON opt-in
   ```
2. **Complete `InboundRoute` Control/Data-Plane Touchpoints**:
   - Domain Entity: `InboundRoute.webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON`.
   - Global & Tenant ORM (`inbound_routes`): `webhook_payload_format: String(32) DEFAULT 'EDI_JSON' NOT NULL` + `CheckConstraint("webhook_payload_format IN ('EDI_JSON', 'BUSINESS_JSON')", name="chk_inbound_routes_webhook_payload_format")`.
   - Replication: Add `webhook_payload_format: str` onto `InboundRouteRecordProtocol` (`_domain_mappers.py`), `map_inbound_route` (`replication_mappers.py`), and `REPLICATION_GRAPH["inbound_route"]`.
   - Application & HTTP DTOs: Expose `webhook_payload_format` on `CreateInboundRouteCmd`, `UpdateInboundRouteCmd`, `CreateInboundRouteRequest`, `UpdateInboundRouteRequest`, and `InboundRouteItem`.
3. **Delivery Contract & Rolling-Deploy Safety**:
   - Thread `webhook_payload_format: WebhookPayloadFormat` through `DeliveryRouterUseCase` → `EXECUTE_DELIVERY_COMMAND` → `ExecuteDeliveryCommand` → `BaseDeliveryStrategy.deliver(...)` (`core/pipeline/delivery/base.py`) → `WebhookDeliveryStrategy` → injected `WebhookPayloadSelector`.
   - **Expand-and-Contract Worker Default**: In `edi-delivery-worker` ([`edi_delivery_worker/data/main.py`](../apps/edi-delivery-worker/src/edi_delivery_worker/data/main.py)), default missing `webhook_payload_format` in deserialized `EXECUTE_DELIVERY_COMMAND` messages to `WebhookPayloadFormat.EDI_JSON` so in-flight queue messages during rolling deploys never fail deserialization.
   - `WebhookPayloadSelector`:
     - **`EDI_JSON`**: loads `uow.edi_jsons.get_edi_jsons_by_trace_id(...)`, filters `isinstance(j.payload, dict)`, attaches `account_id` / `account_name`.
     - **`BUSINESS_JSON`**: loads `uow.business_jsons.get_by_trace_id(...)`, verifies none are `FAILED` due to `CanonicalMappingError`, filters `isinstance(b.payload, dict)`. Fails closed with `TerminalDeliveryError(code=EdiErrorCode.CANONICAL_PAYLOAD_MISSING)` if missing/failed.
   - Add `payload_format: str = WebhookPayloadFormat.EDI_JSON.value` onto `EdiWebhookMetadata` and `EdiWebhookPayload.build(...)` in [`webhook_payload.py`](../packages/edi/src/edi/core/pipeline/webhook_payload.py).

### 6.5 Edit & Replay + Stage Replay ([`ModifyAndReplayUseCase`](../packages/edi/src/edi/application/use_cases/replay/modify_and_replay_use_case.py) & [`stage_replay_processor.py`](../packages/edi/src/edi/application/use_cases/replay/stage_replay_processor.py))

1. **Dispatch by `payload_format` + `doc_index` (Fixing `original_msg` Short-Circuit)**:
   - Currently `ModifyAndReplayUseCase.execute` branches to `_handle_edi_message` whenever `original_msg is not None`, which hijacks completed **outbound** traces (which have both `edi_messages` and JSON rows) away from JSON editing.
   - Clean V1 Contract: Add `payload_format: EditReplayPayloadFormat = EditReplayPayloadFormat.RAW_EDI` and `doc_index: int = 0` to `ModifyAndReplayRequest` & `ModifyAndReplayCommand`. Route explicitly by `command.payload_format`:
     - **`RAW_EDI`**: requires `original_msg`; delegates to `_handle_edi_message`.
     - **`BUSINESS_JSON` / `EDI_JSON`**: allowed strictly when `trace.direction == EdiDirection.OUTBOUND` (rejecting inbound JSON edits with `EdiValidationError`). Loads all `N` rows for `original_trace_id`, replaces payload strictly on the target `doc_index`, re-validates schema + metadata, clones all `N` rows under `new_trace_id` (`status = MessageStatus.RECEIVED`), and emits `request_transformation(source_format=...)` on row `0`.
2. **Stage Replay Parity (`stage_replay_processor.py`)**:
   - Update `DeliveryStageReplayProcessor._replay_inbound` and `_replay_outbound` to clone **both** `edi_jsons` and `business_jsons` (preserving `doc_index`, lineage fields, and emitting the single replay outbox event).
   - Register `BusinessJson` in `EDI_TRACE_STAGE_SPECS` (`trace_specs.py`) and update `TransformStageReplayProcessor` so failed `business_json`-originated traces (where `0` `edi_json` or `edi_messages` rows exist yet) replay from `BusinessJson` cleanly (`source_format = BUSINESS_JSON`).

---

## 7. Database Schema, RLS, Lineage & Trace Queries

Following `.agents/AGENTS.md` (*Single Development Migration File*, *Chunked Retention*, *Control Plane vs. Data Plane*):

1. **Tenant Data Plane (`business_json` + `edi_json` in [`data_plane.py`](../packages/edi/src/edi/adapters/outbound/database/models/data_plane.py))**:
   - Add `doc_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)` to **`EdiJson`** so both tables model `1 row = 1 doc` identically (and update `SqlAlchemyEdiJsonRepository.save` to match `(trace_id, doc_index)` so multi-doc inbound interchanges never collide on row `0`).
   - Add **`BusinessJson`** (`__tablename__ = "business_json"`, inheriting `TenantBase, TenantAwareMixin, TenantTraceLineageOrmModel, TimestampMixin`):
     - Columns: `id` (`edi_biz_json_*`), `tenant_id`, `trace_id`, `parent_trace_id`, `original_trace_id`, `replay_count`, `direction`, `doc_index` (`NOT NULL DEFAULT 0`), `trading_partner_id`, `partner_account_id`, `account_id`, `account_name`, `transaction_type`, `standard`, `document_type`, `schema_version`, `business_metadata` (JSONB), `payload` (`Mapped[JsonValue | None]`, JSONB), `storage_uri`, `status`, `status_message`, `error_code`, `error_details`, `created_at`, `updated_at`.
     - Constraint: `CheckConstraint("(payload IS NOT NULL OR storage_uri IS NOT NULL)", name="chk_business_json_data_or_uri")` — strictly non-null!
     - Indexes: `ix_business_json_tenant_id`, `ix_business_json_trace_id`, composite `ix_business_json_trace_doc` `(trace_id, doc_index)`, `transaction_type`, `document_type`, and GIN index `ix_business_json_business_metadata` (`postgresql_using="gin"`).
     - **PostgreSQL Row-Level Security (RLS)**: `ENABLE ROW LEVEL SECURITY` on `business_json` with a `FOR ALL` policy `tenant_isolation_business_json` matching [`f509500b75a4_tenant_initial_schema.py`](../packages/edi/src/edi/adapters/outbound/database/migrations/tenant/versions/f509500b75a4_tenant_initial_schema.py#L830-L837).
   - **Hydration & Retention**:
     - Hydrate S3-offloaded payloads (`storage_uri IS NOT NULL`) via [`hydrate_json_payload`](../packages/edi/src/edi/adapters/outbound/database/payload_hydration.py) cleanly in `BusinessJsonRepository` AND `GetEdiTraceUseCase._hydrate_business_jsons(...)`.
     - Note: [`sqlalchemy_edi_data_retention_cleanup_repository.py`](../apps/edi-dp-jobs-worker/src/edi_dp_jobs_worker/adapters/outbound/database/sqlalchemy_edi_data_retention_cleanup_repository.py) currently purges `ProcessedEvent` (`events_processed`) and `TraceEvent` (`trace_events`); add new chunked retention methods (`LIMIT` batches + `await asyncio.sleep(0.1)`) for `business_json` (and `edi_json`) cleanup.
2. **Trace Waterfall, Lineage, Search Filters & Diagnostics**:
   - **DTO vs Wire Alignment**:
     - Backend Application [`GetEdiTraceUseCase`](../packages/edi/src/edi/application/use_cases/trace/get_edi_trace_use_case.py) + `EdiTraceDTO` expose `business_jsons: tuple[BusinessJsonDTO, ...] = ()` (plural, matching `edi_jsons`), checking `not business_jsons` alongside `edi_message is None and not edi_jsons and not api_gateways` before returning `TraceNotFoundEdiError` (and resolving `TradingPartner` / `_hydrate_edi_message` / `RoutingResolutionUseCase` from `business_json` when an outbound trace has not generated `edi_messages` yet).
     - HTTP [`EdiTraceResponse`](../../../core/platform/apps/unified-api/src/unified_api/adapters/inbound/http/edi/dtos/transactions.py) & UI `TransactionDetailResponseSchema` expose `business_json` (singular field name, array of ordered docs, matching existing `edi_json` field convention).
   - **Trace Lineage**: Update `GetEdiTraceLineageUseCase` and `_lineage_index.py` so lineage trees resolve `parent_trace_id` / `original_trace_id` across `BusinessJson` traces when `edi_json` and `edi_messages` have 0 rows.
   - **Transaction Metrics, List Filters & Diagnostics (`TransactionQueryRepository` + `derive_trace_diagnostics` in `summary.py`)**:
     - Union `business_agg_cte` into `trace_keys_cte` in both `_build_transaction_metrics_cte` and `_build_unified_transactions_cte`.
     - Update `list_transactions` `EXISTS` filter subqueries (`partner_account_ids`, `transaction_types`, and `search`) to search `OrmBusinessJson` alongside `OrmEdiJson`.
     - Compute `document_count` cleanly as `func.coalesce(json_agg_cte.c.document_count, business_agg_cte.c.document_count, 1)`, keeping 1:1 `ST/UNH` count when `edi_json` exists while reporting exact batch counts for queued `BUSINESS_JSON` traces.
     - Feed both `edi_jsons` and `business_jsons` into `derive_trace_diagnostics`: derive outbound queued/failed transform status directly from `business_jsons` when `edi_jsons` is empty, and surface inbound `CanonicalMappingError` diagnostics on `business_json` cleanly without marking an `EDI_JSON`-routed delivery as `FAILED`.
3. **Authorization & Capabilities Impact**:
   - **Zero new capabilities required**: Continues enforcing existing 4-layer Local PDP tenant capabilities (`edi:transactions:*`, `edi:routes:*`).

---

## 8. EDI Tool & Frontend UI Integration (`@soopa/edi-ui`)

1. **EDI Tool ([`TransformEdiToolPayloadUseCase`](../packages/edi/src/edi/application/use_cases/edi_tools/transform_edi_tool_payload_use_case.py), `dtos/edi_tools.py`, [`edi_tool.tsx`](../packages/ui/src/routes/tenant/edi_tool.tsx), `ediToolHelpers.ts`)**:
   - Extend `TransformEdiToolResult`, `TransformResponse`, and `EdiToolTransformResponse` with optional JSON string fields matching existing `result` / `api_payload`:
     - `business_json: string | null` (`str | None = None`)
     - `business_api_payload: string | null` (`str | None = None`)
     - `normalized_edi_json: string | null` (`str | None = None`) *(Bots AST returned even when input is `Business JSON`, enabling `EdiHumanReadableContainer` to render the `Human Readable` view cleanly)*
   - **When input is `EDI` (`EDI → JSON`)**: Output tabs become **`Human Readable`** | **`Business JSON`** | **`EDI JSON`** *(renamed from `JSON Output`)* | **`API Payload`** *(selector switching between `EDI JSON` API payload [default] and `Business JSON` API payload)*.
   - **When input is `JSON` (`JSON → EDI`)**: Users may paste **either** `Business JSON` or `EDI JSON`:
     - Update `inferJsonInputStandard` (`ediToolHelpers.ts`) to inspect Canonical Business JSON's `standard` field (`"x12"` vs `"edifact"`) so EDIFACT Business JSON (e.g., `ORDERS`, `DESADV`) is never misclassified as `X12`.
     - Keep `normalize_json_to_edi_input` (`edi_tool_payload.py`) domain-pure: return a typed variant indicating `NormalizedEdiJsonInput` vs `NormalizedBusinessJsonInput`; `TransformEdiToolPayloadUseCase` converts `NormalizedBusinessJsonInput` via injected `CanonicalMapperRegistry.to_bots_ast(...)`, feeds the AST into Bots `json_to_edi()`, and returns both `EDI Output` and `normalized_edi_json` (`Human Readable`).
2. **Transaction Detail (`TransactionDetailPage.tsx`, `transactionFormatters.ts`, [`TransactionDetailArtifacts.tsx`](../packages/ui/src/features/transactions/components/TransactionDetailArtifacts.tsx))**:
   - Update UI metadata extractors (`accountLabel`, `headerTitle`, `direction`, default tab in `TransactionDetailPage.tsx` & `transactionFormatters.ts`) to fall back cleanly from `detail.edi_json` to `detail.business_json`.
   - Inside `JsonArtifactTab`, render a clean toggle (**`Business JSON`** | **`EDI JSON`**), defaulting to **`Business JSON`** when `detail.business_json` has mapped rows (and falling back cleanly to **`EDI JSON`** when empty/unmapped).
   - Display a quiet factual note when active webhook delivery uses `EDI_JSON` (`"Webhook delivery format: EDI JSON"`).
   - Enable `canEditJson` only when `direction === 'OUTBOUND'`, and submit `{ modified_payload, payload_format, doc_index }` against the selected tab format (`BUSINESS_JSON` or `EDI_JSON`) and active transaction `doc_index`.

---

## 9. Phased Rollout Plan (Strict Expand-and-Contract Separation)

| Phase | Target Stack / PR | Deliverable & Safety Guarantee |
| :--- | :--- | :--- |
| **Phase 1: Schema & Migrations** | **Schema / Migration PR** (Global + Tenant DB) | Add `business_json` table (with RLS policies, GIN + composite indexes, `chk_business_json_data_or_uri`), `edi_json.doc_index` (`DEFAULT 0`), and `inbound_routes.webhook_payload_format` (`DEFAULT 'EDI_JSON'`, `chk_inbound_routes_webhook_payload_format`). Complete migrations before App containers deploy. |
| **Phase 2: Pure Domain & Core Mappers** | **EDI Core PR** (`domain/canonical/`, `domain/transaction/`, `core/pipeline/metadata_extractor.py`, unit tests) | Implement `BusinessJson` aggregate, `EdiIdPrefix.BUSINESS_JSON`, `OutboundPayloadFormat`, `EditReplayPayloadFormat`, `WebhookPayloadFormat`, `CanonicalMapperRegistry`, `LoadTender204` pilot + `extensions`, `MetadataExtractorService.extract_from_business_json`, and round-trip property tests. Zero production pipeline impact. |
| **Phase 3: API, Workers & Delivery Wiring** | **App / Workers PR** (`error_mapper.py`, `ProcessApiEdiJsonUseCase`, `DispatchOutboundTransformUseCase`, `ComputeTransformUseCase`, `ComputeOutboundTransformUseCase`, `PipelineLifecycleUseCase`, `ModifyAndReplayUseCase`, `stage_replay_processor.py`, `DeliveryRouterUseCase`, `edi-delivery-worker`, `WebhookDeliveryStrategy`, query/lineage repos) | Enforce `422` canonical validation + validate-only `unified-api`, fan-out `1 row = 1 doc`, thread `source_format` cleanly, dual-write transforms in `edi-compute-worker`, sync routing/status across both tables in `PipelineLifecycleUseCase`, and deliver `EDI_JSON` webhooks by default with safe rolling-deploy worker fallback. |
| **Phase 4: UI & EDI Tool** | **Frontend UI PR** (`@soopa/edi-ui`) | Add `Business JSON` tab & `standard` detection to `edi_tool.tsx`, `Business JSON \| EDI JSON` toggle & outbound-only `doc_index` Edit & Replay to `TransactionDetailArtifacts.tsx`, and route-level `Webhook Payload Format` selector on `InboundRouteFormPage`. |

---

## 10. Verification & Enterprise Quality Gates

- **Round-Trip Property Tests**: Bidirectional mappers (`x12_204`, `x12_210`, `x12_850`, `edifact_orders`, etc.) verify deterministic `edi_json -> business_json -> edi_json` preservation including `extensions` and shared-schema `(standard, transaction_type)` resolution.
- **Narrow Integration Tests (`SAVEPOINT`)**:
  - `ProcessApiEdiJsonUseCase` + `error_mapper`: validates Business JSON (`422 CANONICAL_SCHEMA_INVALID` on error), fans out batch `list[JsonDict]` into `N` `business_json` (`202`) or `edi_json` rows (`doc_index = 0..N-1`) with zero Bots calls, and enforces dual-table idempotency.
  - `ComputeOutboundTransformUseCase` + `PipelineLifecycleUseCase`: transforms `N` `business_json` rows → `N` `edi_json` rows + `edi_messages`, and transforms `N` `edi_json` rows → `N` `business_json` rows + `edi_messages`, emitting `TRANSFORMATION_SUCCESSFUL` and syncing `TRANSFORMED` status across both tables.
  - `ComputeTransformUseCase` + `ClassifyInboundAccountsService`: creates `edi_json` and mapped `business_json` atomically (`MessageStatus.PARSED`), isolates `CanonicalMappingError` (`business_json.status = FAILED` while keeping `edi_json` deliverable on `EDI_JSON` routes), and syncs `account_id`/`account_name` onto both tables.
  - `ModifyAndReplayUseCase` & `stage_replay_processor`: edits outbound completed traces on target `doc_index` by explicit `payload_format` without `original_msg` hijack, and clones both tables on stage replay.
  - `WebhookDeliveryStrategy` & `edi-delivery-worker`: sends `edi_json` by default (including missing `webhook_payload_format` backward-safe worker default) and `business_json` with full `account_id`/`account_name` when `InboundRoute.webhook_payload_format == BUSINESS_JSON` (failing closed with `CANONICAL_PAYLOAD_MISSING` if absent/failed).
- **Mandatory Code Quality & Static Checks**:
  - Python: `uv run ruff check`, `uv run mypy` (`0` `Any`, `0` `# type: ignore`), `uv run tach check`, unit `uv run pytest -m "not integration"`, and integration `pnpm test:integration:edi`
  - Frontend: `pnpm exec biome check`, `pnpm --filter @soopa/edi-ui lint`, `typecheck`, `test`, `build`, `pnpm --filter @soopa/dashboard lint`, `typecheck`
