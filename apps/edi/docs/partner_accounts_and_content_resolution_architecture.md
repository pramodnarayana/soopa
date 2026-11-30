# Gold Standard Architecture — Pure Partner Accounts, Asymmetric Inbound EDI Headers & Outbound Envelopes

> **Core SOLID Architectural Laws**: Inbound and outbound EDI wire formats are **asymmetric** (not simple reversals — ISA/GS IDs, qualifiers, versions, and delimiters can differ by direction). Every entity owns exactly one cohesive responsibility:
> - **`TradingPartner`** = Transport pipe & counterparty (`OpenAS2`, `Cleo Saia`, `Cleo Averitt`) — owns AS2 / SFTP connections & certificates.
> - **`PartnerAccount`** = Pure agreed TMS business identity (`Account Name`, `Account ID`, e.g., `Blue Buffalo` / `bluebuffalo`, `Morgan Foods` / `morganfoods`, `Saia` / `saia`) — **zero envelope or match-rule clutter**. Generated internal `tp_...` IDs are **never** exchanged between Soopa and the customer TMS.
> - **`InboundRoute`** = Owns **inbound matching & routing** — binds a `PartnerAccount` (or partner catch-all) with explicit **Inbound EDI Headers** (`ISA Sender`, `ISA Receiver`, `GS Sender`, `GS Receiver`), `Document Type`, optional **`ContentMatchRule`** (`SEGMENT_QUALIFIER` or `JSONPATH` when multiple accounts share the same incoming ISA/GS headers), and **Destination** (`Webhook` / `AS2` / `SFTP`).
> - **`EdiEnvelope`** = Strictly **Outbound EDI Envelope** (`X12` ISA/GS or `EDIFACT` UNB) owned by a `TradingPartner` and reusable across multiple accounts & outbound routes (e.g., create `OpenAS2 Outbound Envelope` once and attach it to both `Blue Buffalo` and `Morgan Foods`).
> - **`OutboundRoute`** = Owns **outbound egress** — maps `(Partner, Account or All Accounts, Doc Type)` → `(Outbound EdiEnvelope, AS2 / SFTP Connection)`.
> - **`transactions[]`** = 100% pure parsed EDI JSON — **zero synthetic platform fields**.

---

## 1. Domain Architecture & Entity Relationships

```mermaid
erDiagram
    TRADING_PARTNER ||--o{ AS2_CONNECTION : "owns transport"
    TRADING_PARTNER ||--o{ SFTP_CONNECTION : "owns transport"
    TRADING_PARTNER ||--o{ PARTNER_ACCOUNT : "has 0..N pure accounts"
    TRADING_PARTNER ||--o{ EDI_ENVELOPE : "owns outbound EDI envelopes"
    PARTNER_ACCOUNT ||--o{ INBOUND_ROUTE : "matched by inbound EDI headers + optional content rule"
    PARTNER_ACCOUNT ||--o{ OUTBOUND_ROUTE : "optional account egress override"
    EDI_ENVELOPE ||--o{ OUTBOUND_ROUTE : "builds outbound EDI wire"
```

### Real-World Example (`Greatlakes` Carrier Tenant)

| Trading Partner | Transport | Pure Accounts (`Name` / `account_id`) | Inbound Route(s) *(Explicit Inbound EDI Headers + optional Content Rule)* | Outbound Envelope(s) | Outbound Route(s) |
| --- | --- | --- | --- | --- | --- |
| **`OpenAS2`** *(Shared header hub)* | 1 AS2 Connection | `Blue Buffalo` (`bluebuffalo`), `Morgan Foods` (`morganfoods`) | • `bluebuffalo`: `ISA/GS = OPENAS2EDI → GLTP` + `L11*CR=BLUEBUFFALO` → `Greatlakes Webhook`<br>• `morganfoods`: `ISA/GS = OPENAS2EDI → GLTP` + `L11*CR=MORGAN` → `Greatlakes Webhook` | **1 shared envelope**: `OpenAS2 Outbound` (`GLTP → OPENAS2EDI`) | `bluebuffalo` & `morganfoods` *(or 1 `All accounts` route)* → `OpenAS2 Outbound` + `OpenAS2 AS2` |
| **`OpenAS2`** *(Distinct header hub)* | 1 AS2 Connection | `Blue Buffalo` (`bluebuffalo`), `Morgan Foods` (`morganfoods`) | • `bluebuffalo`: `ISA/GS = BLUEBUF → GLTP` → `Greatlakes Webhook`<br>• `morganfoods`: `ISA/GS = MORGANFD → GLTP` → `Greatlakes Webhook` | `BlueBuf Outbound`, `Morgan Outbound` | `bluebuffalo` → `BlueBuf Outbound` + AS2; `morganfoods` → `Morgan Outbound` + AS2 |
| **`Cleo Saia`** *(1:1 direct)* | 1 AS2 Connection | `Saia` (`saia`) | • `saia`: `ISA/GS = SAIA → GLTP` → `Greatlakes Webhook` | `Saia Outbound` (`GLTP → SAIA`) | `saia` *(or `All accounts`)* → `Saia Outbound` + `Cleo Saia AS2` |

---

## 2. Domain Aggregates, Identifiers, Events & Error Taxonomy

### 2.1 Identifiers & Events
- **ID Prefix**: `EdiIdPrefix.EDI_PARTNER_ACCOUNT = "edi_acct"` (via `seedwork.utils.generate_id`).
- **Domain Events** (`ProvisioningEvent` on `PartnerAccount` aggregate root, drained automatically by `SqlAlchemyPartnerAccountRepository.save()` / `delete()`):
  - `EdiEventType.edi_partner_account_created`
  - `EdiEventType.edi_partner_account_updated`
  - `EdiEventType.edi_partner_account_deleted`

### 2.2 Error Taxonomy (`EdiErrorCode` → HTTP Status)

| `EdiErrorCode` | HTTP Status | Trigger |
| --- | --- | --- |
| `ACCOUNT_NOT_FOUND` | `404 Not Found` | `partner_account_id` or `account_id` does not exist for tenant |
| `ACCOUNT_ALREADY_EXISTS` | `409 Conflict` | Duplicate `(tenant_id, lower(account_id))` |
| `ACCOUNT_IN_USE` | `409 Conflict` | Attempt to delete a `PartnerAccount` referenced by any active `InboundRoute` or `OutboundRoute` |
| `ENVELOPE_IN_USE` | `409 Conflict` | Attempt to delete an outbound `EdiEnvelope` referenced by any active `OutboundRoute` |
| `INVALID_CONTENT_MATCH_RULE` | `422 Unprocessable Entity` | Malformed `ContentMatchRule`, or `PASSTHROUGH` `InboundRoute` configured with a `content_match_rule` |

### 2.3 Typed `ContentMatchRule` Value Object (on `InboundRoute`)
Our Bots X12 parser emits **positional X12 element keys** (`L11.L1101`, `L11.L1102`, `N1.N101`, `N1.N104`, `REF.REF01`, `REF.REF02`). `ContentMatchRule` (`edi.domain.routing.content_match_rule`) is a frozen discriminated union evaluated **only** on `InboundRoute` when multiple accounts share the same incoming EDI headers:

1. **`SEGMENT_QUALIFIER`** *(primary strategy — recursively traverses parsed transaction AST)*:
   ```json
   {
     "rule_type": "SEGMENT_QUALIFIER",
     "transaction_type": "204",
     "segment": "L11",
     "qualifier_element": "L1102",
     "qualifier_value": "CR",
     "value_element": "L1101",
     "equals": "BLUEBUFFALO"
   }
   ```
   - **UI Presets** auto-populate real positional keys so operators never memorize element numbers:
     - `L11 Reference` → `qualifier_element="L1102"`, `value_element="L1101"`
     - `N1 Party / Bill-To` → `qualifier_element="N101"`, `value_element="N104"`
     - `REF Reference` → `qualifier_element="REF01"`, `value_element="REF02"`
2. **`JSONPATH`** *(escape hatch for arbitrary EDIFACT/X12 paths, evaluated via `seedwork.json_extractor.GenericJsonExtractor`)*:
   ```json
   {
     "rule_type": "JSONPATH",
     "transaction_type": "*",
     "path": "$..N1[?(@.N101=='BT')].N104",
     "equals": "BLUEBUFFALO"
   }
   ```
- All string comparisons normalize via `.strip().upper()` so fixed-width X12 padding never breaks matching.

---

## 3. Database Schema (Pure SOLID + 3NF)

Amended in place inside the single dev migrations (`4741975849db_initial_schema.py` and `f509500b75a4_tenant_initial_schema.py`) and replicated declaratively via `REPLICATION_GRAPH` (9 entities in strict topological FK order).

### Table-by-Table Summary

| Table | Role | Key Columns & Constraints |
| --- | --- | --- |
| **`trading_partners`** | Pure transport counterparty | Unchanged |
| **`edi_envelopes`** | Pure **Outbound** EDI wire-format envelope | Owned by `trading_partner_id`; zero account coupling |
| **`partner_accounts`** | Pure agreed TMS business identity | `id`, `tenant_id`, `trading_partner_id`, `account_id`, `name`, `status` (`ACTIVE`/`INACTIVE`). **Zero envelope or match-rule columns.** |
| **`inbound_routes`** | Explicit Inbound EDI Headers + optional `content_match_rule` → `partner_account_id` + Destination | `trading_partner_id`, `partner_account_id` (FK), `isa_sender_id`, `isa_receiver_id`, `gs_sender_id`, `gs_receiver_id`, `transaction_type`, **`content_match_rule` (JSONB NULL)**, `processing_mode`, destination FKs. Check: `processing_mode != 'PASSTHROUGH' OR content_match_rule IS NULL`. |
| **`outbound_routes`** | Account / Partner outbound egress → Outbound Envelope + Connection | `trading_partner_id`, `partner_account_id` (nullable FK), `edi_envelope_id` (FK), `transaction_type`, `as2_connection_id` XOR `sftp_connection_id` + active unique index |
| **`edi_messages`** | Raw wire EDI message metadata | Includes `sender_id`, `receiver_id`, `gs_sender_id`, `gs_receiver_id`, `envelope_version`, `usage_indicator` |
| **`edi_json`** | Parsed transaction JSON + resolved Account snapshot | `partner_account_id`, `account_id`, `account_name` (indexed for Explorer filtering & immutable Webhook metadata; `payload` stays 100% pure EDI JSON) |

### 3.1 Table: `partner_accounts`

| Column | Type | Constraints | Purpose |
| --- | --- | --- | --- |
| `id` | `VARCHAR(128)` | `PK` (`edi_acct_...`) | Internal surrogate ID |
| `tenant_id` | `VARCHAR(128)` | `NOT NULL`, indexed | Tenant isolation |
| `trading_partner_id` | `VARCHAR(128)` | `FK -> trading_partners.id (RESTRICT)` | Owning AS2/SFTP counterparty |
| `account_id` | `VARCHAR(128)` | `NOT NULL` | Agreed business Account ID (e.g., `bluebuffalo`, `saia`) |
| `name` | `VARCHAR(255)` | `NOT NULL` | Display Account Name (e.g., `Blue Buffalo`, `Saia`) |
| `status` | `VARCHAR(32)` | `NOT NULL DEFAULT 'ACTIVE'` | `ACTIVE` \| `INACTIVE` |
| `created_at`, `updated_at`, `deleted_at` | `TIMESTAMPTZ` | Standard mixins (`deleted_at` Control Plane only) | Audit & soft delete |

- **Control Plane Constraints**:
  - `chk_partner_accounts_status`: `status IN ('ACTIVE', 'INACTIVE')`
  - `uq_partner_accounts_tenant_account_id_active`: `UNIQUE (tenant_id, lower(account_id)) WHERE deleted_at IS NULL`
- **Data Plane Replica (`tenant` DB)**: Mirrors sibling replicated config tables — hard-deleted by `EdiConfigSink` (non-unique lookup index `ix_partner_accounts_tenant_account_id_lower`).

### 3.2 `inbound_routes` & `outbound_routes`
- **`inbound_routes`**:
  - Explicit Inbound EDI Header columns: `isa_sender_id`, `isa_receiver_id`, `gs_sender_id`, `gs_receiver_id`.
  - Optional `content_match_rule JSONB NULL` (`SEGMENT_QUALIFIER` | `JSONPATH`).
  - `partner_account_id VARCHAR(128) NULL FK -> partner_accounts.id (RESTRICT)` (indexed).
  - Constraints:
    - `chk_inbound_routes_account_requires_partner`: `partner_account_id IS NULL OR trading_partner_id IS NOT NULL`
    - `chk_inbound_routes_content_rule_requires_transform`: `processing_mode != 'PASSTHROUGH' OR content_match_rule IS NULL`
- **`outbound_routes`**:
  - `partner_account_id VARCHAR(128) NULL FK -> partner_accounts.id (RESTRICT)` + `edi_envelope_id VARCHAR(128) NULL FK -> edi_envelopes.id (RESTRICT)` + active unique index `ix_outbound_routes_unique_partner_account_txn` on `(tenant_id, trading_partner_id, COALESCE(partner_account_id, ''), transaction_type) WHERE active = true AND deleted_at IS NULL`.

### 3.3 Replication (`REPLICATION_GRAPH`) & 3-Phase Snapshot Sync Safety
Strict topological FK order (9 entities, all `include_shared=False`):
1. `local_as2_profile`
2. `trading_partner`
3. `as2_connection`
4. `sftp_connection`
5. `webhook`
6. `edi_envelope`
7. `partner_account`
8. `inbound_route` *(replicates `partner_account_id` and `content_match_rule`)*
9. `outbound_route`

---

## 4. Runtime Pipeline, Unified Inbound Matching & Outbound Contract

### 4.1 End-to-End Sequence Flow (Strict 4-Container SRP)

```mermaid
sequenceDiagram
    participant UI as Dashboard UI
    participant CP as Unified API (Control Plane)
    participant Sync as Config Sync SSE Watch
    participant Shard as Tenant Shard DB
    participant Ingest as AS2 / SFTP Ingest
    participant Compute as Compute Worker (Pure EDI)
    participant Orch as Orchestrator (Match Route & Stamp Account)
    participant Deliv as Delivery Worker (Pure Transport)
    participant WH as Customer Webhook

    UI->>CP: POST /edi/accounts (Blue Buffalo / bluebuffalo)
    UI->>CP: POST /edi/inbound-routes (Account + Explicit ISA/GS + optional L11 Rule -> Webhook)
    CP-->>Sync: SSE deltas (partner_account, inbound_route)
    Sync->>Shard: Upsert partner_accounts + inbound_routes
    Ingest->>Shard: Extract ISA + GS + ST, validate route (DEFERRED_TO_CONTENT_RULE if rule-scoped), save EdiMessage
    Ingest->>Compute: Dispatch COMPUTE_TRANSFORMATION_COMMAND
    Compute->>Compute: Pure EDI -> JSON (AST + envelope_version + P/T)
    Compute->>Shard: Save pure EdiJson + emit TRANSFORMATION_SUCCESSFUL
    Orch->>Orch: Unified InboundRoute resolution (ISA/GS headers + DocType + optional ContentMatchRule)
    Orch->>Shard: Stamp matched route's partner_account_id, account_id, account_name on EdiJson
    Orch->>Deliv: Emit untouched EXECUTE_DELIVERY_COMMAND
    Deliv->>Shard: Read EdiMessage + EdiJson
    Deliv->>WH: POST EdiWebhookPayload (metadata.account_id/name + envelope + pure transactions[])
```

### 4.2 Unified Inbound Route & Account Resolution (`inbound_resolution.py`)
One single pure domain engine resolves **both** the winning `InboundRoute` and its `PartnerAccount`:

1. **Header Matching (Explicit, Case-Insensitive `.strip().upper()`):**
   - If route specifies `isa_sender_id`/`isa_receiver_id`, incoming ISA sender & receiver MUST match exactly.
   - If route specifies `gs_sender_id` and/or `gs_receiver_id`, incoming GS sender/receiver MUST match (if incoming GS is unavailable pre-parse at ingress, GS-constrained routes defer to post-parse).
2. **Content Match Rule (`content_match_rule`):**
   - **Pre-parse (`payload=None` at `edi-as2-server`)**: Active header-compatible routes with `content_match_rule` (or GS-constrained routes when GS wasn't parsed) cannot be evaluated yet — if no header-only route takes precedence or multiple content-rule routes apply, return `DEFERRED_TO_CONTENT_RULE` so AS2 returns a positive MDN and dispatches to Compute.
   - **Post-parse (`payload` present in `edi-orchestrator-worker`)**: Routes with `content_match_rule` match **only** if `matches_content_rule(rule, transaction_type=..., payload=payload)` is `True`.
3. **Deterministic Precedence Tiers (lower = higher specificity):**
   - **Account-filtered mode** *(when `DeliveryRouterUseCase` already knows `partner_account_id` from `EdiJson`)*: filters to routes matching that `partner_account_id` (falling back to partner-wide `partner_account_id=None` routes).
   - **Specificity score** within a Trading Partner:
     1. Content Rule + Explicit Headers (`ISA+GS` > `ISA`) + Exact DocType
     2. Content Rule + Explicit Headers (`ISA+GS` > `ISA`) + Wildcard DocType (`*`)
     3. Content Rule + Wildcard Headers + Exact DocType
     4. Content Rule + Wildcard Headers + Wildcard DocType (`*`)
     5. Header-Only (`ISA+GS` > `ISA`) + Exact DocType
     6. Header-Only (`ISA+GS` > `ISA`) + Wildcard DocType (`*`)
     7. Partner Wildcard Headers + Exact DocType
     8. Partner Wildcard Headers + Wildcard DocType (`*`)
     9. VAN / Partner-Wildcard + Explicit ISA (+GS) + Exact DocType
     10. VAN / Partner-Wildcard + Explicit ISA (+GS) + Wildcard DocType (`*`)
   - **Determinism**: Exactly 1 route in highest tier → `ACTIVE` (returns `route_id` + `partner_account_id`). >1 routes in highest tier → `AMBIGUOUS`.

### 4.3 Pure Enriched Inbound Webhook Payload (`EdiWebhookPayload`)
`transactions[]` stays **100% pure parsed EDI JSON**; platform identity and wire headers live exclusively in `metadata`:

```json
{
  "metadata": {
    "trace_id": "trc_01J...",
    "direction": "INBOUND",
    "trading_partner_id": "tp_c72f72...",
    "account_id": "bluebuffalo",
    "account_name": "Blue Buffalo",
    "envelope": {
      "standard": "X12",
      "version": "004010",
      "usage_indicator": "P",
      "isa_sender_id": "OPENAS2EDI",
      "isa_receiver_id": "GLTP",
      "gs_sender_id": "OPENAS2EDI",
      "gs_receiver_id": "GLTP",
      "control_number": "000049775"
    }
  },
  "transactions": [
    { "...100% pure EDI JSON transaction..." }
  ]
}
```

### 4.4 Outbound Submission (`POST /api/v1/edi_json`)
- **Strict Account-ID-Only Contract:**
  - `account_id: ConstrainedId` (**required** — generated `tp_...` IDs are **never** accepted by the TMS API).
  - `transaction_type: str | None = None`
  - `payload: JsonDict | list[JsonDict]`
  - Inactive or unknown `account_id` returns `422` / `404`.
- **4-Tier Outbound Route Precedence** (shared identically by `DispatchOutboundTransformUseCase` and `DeliveryRouterUseCase`):
  1. `(trading_partner_id, partner_account_id, transaction_type)`
  2. `(trading_partner_id, partner_account_id, '*')`
  3. `(trading_partner_id, partner_account_id IS NULL, transaction_type)` *(shared partner route)*
  4. `(trading_partner_id, partner_account_id IS NULL, '*')` *(shared partner catch-all)*
- **Outbound Envelope Selection:**
  1. `outbound_route.edi_envelope_id` *(explicitly attached reusable Outbound Envelope, e.g., `OpenAS2 Outbound Envelope` shared across `Blue Buffalo` and `Morgan Foods`)*
  2. Single partner `EdiEnvelope` fallback if `edi_envelope_id` is omitted (fails closed with error if >1 envelopes exist).

---

## 5. Control Plane HTTP API (`unified-api`)

- **`/api/v1/tenants/{tenant_id}/edi/accounts`** *(Pure Identity CRUD)*:
  - `GET /accounts?trading_partner_id=...`
  - `POST /accounts` → `{ trading_partner_id, name, account_id, status }` → `201` / `409 ACCOUNT_ALREADY_EXISTS`
  - `PATCH /accounts/{id}` → `{ name?, account_id?, status? }` → `200` / `409`
  - `DELETE /accounts/{id}` → `204` / `409 ACCOUNT_IN_USE`
- **`/api/v1/tenants/{tenant_id}/edi/inbound-routes`**:
  - Accepts `partner_account_id`, explicit Inbound EDI Headers (`isa_sender_id`, `isa_receiver_id`, `gs_sender_id`, `gs_receiver_id`), and optional typed `content_match_rule` (`SEGMENT_QUALIFIER` | `JSONPATH`).
- **`/api/v1/tenants/{tenant_id}/edi/envelopes`** *(Outbound EDI Envelopes)*:
  - `DELETE /envelopes/{id}` checks `outbound_routes` references (`409 ENVELOPE_IN_USE`).
- **`POST /api/v1/edi_json`**:
  - Requires `account_id` (e.g., `"bluebuffalo"`, `"saia"`).

---

## 6. Frontend UX (`@soopa/edi-ui`)

1. **Trading Partner → `Accounts` tab (`AccountsPanel.tsx`)**:
   - Ultra-simple 2-field form: **`Account Name`** + **`Account ID`** + **`Status`** — zero envelope or match-rule clutter.
2. **Trading Partner → `Inbound` tab (`InboundPanel.tsx` & `InboundRouteFormPage.tsx`)**:
   - **Account** selector (first-class, binds incoming EDI to the agreed TMS account).
   - **Inbound EDI Headers** (always visible, first-class — NOT hidden under "Advanced", NOT called "Envelope"): `ISA Sender ID`, `ISA Receiver ID`, `GS Sender ID`, `GS Receiver ID`, `Document Type`.
   - **Content Match Rule (Optional)** (collapsible with guided presets: `L11 Reference`, `N1 Party / Bill-To`, `REF Reference`, `JSONPath` — used when multiple accounts share the same incoming ISA/GS headers).
   - **Destination & Processing** (`Webhook` / `AS2` / `SFTP` + `Transform` / `Passthrough`).
3. **Trading Partner → `Outbound` tab (`OutboundPanel.tsx` & `OutboundRouteFormPage.tsx`)**:
   - Top compact **Outbound Envelopes** section (`+ Add Outbound Envelope`, Edit, Delete) — create reusable envelopes (e.g., `OpenAS2 Outbound`) right on the Outbound tab.
   - **Outbound Routes** section — bind Account (or `All accounts`) + Document Type + Connection + Outbound Envelope (with inline `+ Create New Envelope` shortcut).
4. **Transaction Explorer & Detail**:
   - Displays `Account` (`Blue Buffalo · bluebuffalo`) badge and `account_id` filter.

---

## 7. Rollout & Verification Plan

- **Infra PR (`provision-infra.yml`):** Not required (zero new AWS/Pulumi resources).
- **App + Migration + UI PR:** Single clean V1 rollout amending `4741975849db_initial_schema.py` (global) and `f509500b75a4_tenant_initial_schema.py` (tenant) in place. Re-run local migrations after implementation.
- **Quality Gates:** `ruff`, `tach check`, `mypy`, `pytest` (Python), plus `oxlint`, `tsc --noEmit`, `vitest run`, `tsup build`, `vite build` (TypeScript).
