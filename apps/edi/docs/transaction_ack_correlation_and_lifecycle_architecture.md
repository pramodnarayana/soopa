# Gold-Standard Architecture — Bilateral 997 Correlation & Business Lifecycle Threading

> **Status**: Proposed for Implementation (Clean V1 — zero legacy shims)  
> **Scope**: `apps/edi` (Domain, Metadata Extractors, Application, PostgreSQL Data-Plane Read Model, HTTP Router) & `apps/edi/packages/ui` (Transactions Grid & Detail View)  
> **Trigger**: Customer support cannot identify from the Transactions list rows which document a `997` acknowledged, whether a source document's `997` succeeded or failed, or inspect all related business documents (`204 → 997 → 990 → 214 → 210` / `850 → 810`) cleanly via either 1-click thread search or inside the transaction detail view.

---

## 1. Current State & Root-Cause Gap Analysis

Based on the live codebase, there are **four specific structural blind spots**:

1. **List Query Excludes `ack_receipts`**:
   - `apps/edi/packages/edi/src/edi/adapters/outbound/database/data_plane/transaction_query_repository.py` (`_build_unified_transactions_cte`) unions only `edi_messages`, `edi_jsons`, and `api_gateway` receipts.
   - `TransactionSummary` (`apps/edi/packages/edi/src/edi/domain/transaction/summary.py`) and `TransactionSummarySchema` (`apps/edi/packages/ui/src/features/transactions/types.ts`) carry no acknowledgment link fields (`ack_target` or `outbound_ack`).
2. **Outbound `997` Rows Have No Business Identity**:
   - `IssueFunctionalAckUseCase._persist_ack_bundle` (`apps/edi/packages/edi/src/edi/application/use_cases/pipeline/issue_functional_ack_use_case.py`) creates an outbound `EdiMessage` (`transaction_type="997"`) without an `EdiJson` row.
   - `TransactionDocumentCell` (`apps/edi/packages/ui/src/features/transactions/components/TransactionStatusPrimitives.tsx`) falls back to displaying only the `997`'s own ISA13 control number (e.g., `#000000001`) and `sys_trace_...`.
3. **`ack_code` (`A`/`E`/`R`) Is Discarded Before Persistence**:
   - `GeneratedFunctionalAck` (`apps/edi/packages/edi/src/edi/ports/outbound/functional_ack_generator_port.py`) produces `ack_code` (`"A"`, `"E"`, `"R"`), logged during dispatch but never persisted on `AckReceipt` (`apps/edi/packages/edi/src/edi/domain/transaction/ack_receipt.py`).
4. **Incomplete Business Threading & Missing `210` Load Correlation**:
   - Searching a Load `#` (e.g. `LOAD-88412`) today **misses**:
     - Correlated **`997`** rows (because `997` has no `load_number` in `edi_jsons`).
     - Correlated **`210` Freight Invoice** rows: `X12_210_MAPPING` (`apps/edi/packages/edi/src/edi/domain/metadata/extractors.py`) extracts only `invoice_number` (`$..B3.B302`) and omits `load_number` (`$..B3.B304`). *(Contrast `X12_810_MAPPING`, which already extracts both `invoice_number` and `po_number`.)*
   - There is no **Related Lifecycle Documents** view inside `TransactionDetailPage` (`apps/edi/packages/ui/src/features/transactions/components/TransactionDetailPage.tsx`) linking `204 → 997 → 990 → 214s → 210` when inspecting a document.

---

## 2. Gold-Standard Product & UX Architecture

Enterprise EDI platforms separate **1:1 transport/syntax acknowledgments (`997`)** from **N:M business lifecycle threads (`204 / 990 / 214 / 210` and `850 / 810`)** so the main grid stays scannable at high volume while full thread inspection takes one click:

### 2.1 Main Transactions Grid (`TransactionsPage`): Crisp Rows + 1-Click Thread Pivot
Do **not** stuff multi-doc badge lists (`997`, `990`, `214 x3`, `210`) into every row of the paginated table—multi-row fanout adds visual clutter and expensive self-joins on every list page. Instead:

1. **On every `997` Row (`TransactionDocumentCell`)**:
   - **Type Badge**: `997`
   - **Primary Title**: **`For 204 · LOAD-88412`** *(falls back to `For 204 · ISA #0042` if inbound transform failed before JSON extraction, or `For Trace sys_trace_...`)*
   - **ACK Code Pill**: Compact semantic badge beside title: **`Accepted (A)`** (healthy), **`Partial (E)`** (warning), **`Rejected (R)`** (critical)
   - **Secondary Line**: **`997 #000000001 · → Open 204`** *(interactive button calling `e.stopPropagation()` to jump directly to `ack_target.trace_id`)*

2. **On Business Document Rows (`204`, `990`, `214`, `210`, `850`, `810`)**:
   - **Document Cell**:
     - Primary reference: e.g., `LOAD-88412` on `204`/`990`/`214`, or `INV-9021` on `210`/`810`.
     - **Clickable Thread Filter Pill** whenever a shared `correlation_ref` (`load_number` or `po_number`) is present (e.g., `Load: LOAD-88412` on a `210`): clicking it populates the Transactions search/thread filter in 1 click (stopping row click propagation), immediately filtering the table to **all** related rows (`204`, `997`, `990`, `214`s, `210`) in chronological order.
   - **Status Cell (`TransactionStatusCell`)**:
     - Keeps a **single compact `997` chip** (1:1 with the interchange envelope):
       - `SENT`: **`997 Sent · A`** *(clickable → navigates to `outbound_ack.ack_trace_id`)*
       - `PENDING`: **`997 Pending`**
       - `FAILED`: **`997 Failed`** *(surfaced immediately during triage without opening each row)*
       - No `997` / not required: omitted (clean row).

3. **Server-Side Search & Faceted Filters (`TransactionsPage`)**:
   - **Unified Correlated Search**: Searching `LOAD-88412` (or `PO-450019`, `INV-9021`, inbound `trace_id`, or `ISA13`) deterministically returns **both**:
     - Every matching business document (`204`, `990`, `214`, `210` / `850`, `810`)
     - Every correlated `997` acknowledging any of those documents.
   - **`Ack Status` Facet Filter**: `997 Sent`, `997 Pending`, `997 Failed`, `No 997` for one-click operational triage.

### 2.2 Transaction Detail View (`TransactionDetailPage`): Full Lifecycle Strip
When support opens **any** document in a thread (`204`, `997`, `990`, `214`, `210`, `850`, `810`), render a clean **Related Lifecycle Documents Strip** directly above the tabs (and enriched `PageHeader` for `997` traces):

- **Header for `997` Traces**: Title becomes **`997 · Ack for 204 (LOAD-88412)`** with disposition badge (`Accepted (A)` / `Rejected (R)`).
- **Related Documents Strip** (loaded via `GET .../transactions/{trace_id}/related`):
  - Renders chronological, clickable pills for the correlated chain sharing the business correlation key + linked ACKs:
    `[✓ 204 Inbound · LOAD-88412]` → `[✓ 997 Outbound (A)]` → `[✓ 990 Outbound · Accepted]` → `[✓ 214 x2]` → `[✗ 210 Inbound · Failed]`
  - Highlights the **currently viewed trace**; clicking any sibling jumps straight to that trace detail page.

```mermaid
flowchart TB
    Search["1-Click Filter / Search: 'LOAD-88412'"] --> List

    subgraph List["Transactions Table (List View — Crisp 1-to-1 Row Signals)"]
      R1["204 Inbound · LOAD-88412 | Delivered · [997 Sent · A] | [Filter Thread]"]
      R2["997 Outbound · For 204 · LOAD-88412 | [Accepted (A)] · [→ Open 204]"]
      R3["990 Outbound · LOAD-88412 | Delivered · [997 Sent · A]"]
      R4["214 Outbound · LOAD-88412 | Delivered · [997 Sent · A]"]
      R5["210 Inbound · INV-9021 (Load: LOAD-88412) | Failed · [Filter Thread]"]
    end

    R1 -. "Open Detail" .-> Detail
    subgraph Detail["TransactionDetailPage (Single Trace Detail — Full Lifecycle Chain)"]
      Strip["Related Lifecycle Strip: [204] → [997 (A)] → [990] → [214] → [210 (Failed)]"]
    end
```

---

## 3. Domain, Extractor & Schema Architecture

### 3.1 Metadata Extractor Fix (`domain/metadata/extractors.py`)
Update `X12_210_MAPPING` (`apps/edi/packages/edi/src/edi/domain/metadata/extractors.py`) so Motor Carrier `210` Freight Invoices carry their Shipment/Load identifier alongside `invoice_number`:
- Keep `"invoice_number": "$..B3.B302"` and `"business_reference": "$..B3.B302"` (so primary doc ref remains the Invoice `#`).
- Add **`"load_number": "$..B3.B304"`** (X12 210 `B304` — Shipment Identification Number).

### 3.2 Pure Domain Models (`domain/transaction/`)

1. **Enrich `AckReceipt`** (`apps/edi/packages/edi/src/edi/domain/transaction/ack_receipt.py`):
   - Add `FunctionalAckCode` (`StrEnum`): `ACCEPTED = "A"`, `ACCEPTED_WITH_ERRORS = "E"`, `REJECTED = "R"`.
   - Add fields:
     - `ack_code: FunctionalAckCode | None = None`
     - `acknowledged_control_number: str | None = None` *(source inbound interchange's `ISA13`/`GS06` control #)*
   - Update `create_outbound_pending(...)` and `create_outbound_failed(...)` cleanly (zero compatibility shims).

2. **Business Correlation & ACK Read Value Objects** (`apps/edi/packages/edi/src/edi/domain/transaction/summary.py`):
   - `BusinessCorrelationType` (`StrEnum`): `LOAD = "LOAD"`, `PO = "PO"`, `INVOICE = "INVOICE"`
   - `BusinessCorrelationRef` (`@dataclass(frozen=True, kw_only=True)`):
     - `key_type: BusinessCorrelationType`, `value: str` *(e.g. `LOAD-88412`, `PO-450019` — pure helper `extract_business_correlation_ref(metadata)` prioritizes shared thread keys `shipment_id` / `load_number` / `po_number` before fallback `invoice_number`)*
   - `TransactionAckSummary` *(present on business document rows when an ACK exists)*:
     - `ack_receipt_id: str`, `ack_trace_id: str | None`, `type: AckReceiptType`, `status: AckReceiptStatus`, `control_number: str | None`, `ack_code: FunctionalAckCode | None`
   - `TransactionAckTarget` *(present on `997`/ACK rows)*:
     - `trace_id: str`, `direction: str`, `transaction_type: str | None`, `business_reference: str | None`, `correlation_ref: BusinessCorrelationRef | None`, `interchange_control_no: str | None`, `ack_code: FunctionalAckCode | None`, `ack_status: AckReceiptStatus`
   - `AckFilterStatus` (`StrEnum`): `SENT`, `PENDING`, `FAILED`, `NONE`
   - `RelatedTransactionItem` *(lightweight node for the Detail Lifecycle Strip)*:
     - `trace_id: str`, `direction: str`, `transaction_type: str | None`, `overall_status: TransactionOverallStatus`, `business_reference: str | None`, `interchange_control_no: str | None`, `relationship: str` (`"SOURCE" | "ACK_997" | "LIFECYCLE"`), `ack_code: FunctionalAckCode | None`, `created_at: datetime`
   - Extend `TransactionSummary`:
     - `correlation_ref: BusinessCorrelationRef | None = None`
     - `outbound_ack: TransactionAckSummary | None = None`
     - `ack_target: TransactionAckTarget | None = None`
   - Extend `TransactionListCriteria`:
     - `ack_statuses: tuple[AckFilterStatus, ...] = ()`

### 3.3 Single Tenant Migration Amendment & Repository Mapper
Per the monorepo **Single Development Migration File** rule:
- Update ORM model `AckReceipt` (`apps/edi/packages/edi/src/edi/adapters/outbound/database/models/data_plane.py`) and amend `apps/edi/packages/edi/src/edi/adapters/outbound/database/migrations/tenant/versions/f509500b75a4_tenant_initial_schema.py` in place:
  - `ack_code: VARCHAR(8), nullable=True`
  - `acknowledged_control_number: VARCHAR(64), nullable=True`
- Map explicitly via dot notation in `apps/edi/packages/edi/src/edi/adapters/outbound/database/data_plane/ack_receipt_repository.py`.
- Persist `ack_code=FunctionalAckCode(generated.ack_code)` and `acknowledged_control_number=edi_msg.interchange_control_no` inside `IssueFunctionalAckUseCase._persist_ack_bundle`.

---

## 4. Backend Queries & API Contracts (Zero N+1)

### 4.1 `SqlAlchemyTransactionQueryRepository` Enhancements
1. **Single-Query CTE Correlation in `_build_unified_transactions_cte(tenant_id)`**:
   - `ack_for_trace_cte`: distinct on `OrmAckReceipt.trace_id` (`WHERE direction = 'OUTBOUND'`) → populates `outbound_ack`.
   - `ack_by_ack_trace_cte`: joins `OrmAckReceipt.ack_trace_id == trace_keys_cte.c.trace_id` onto the source interchange's `msg_cte` / `json_first_cte` → populates `ack_target` (source `trace_id`, `transaction_type`, `business_metadata`, `interchange_control_no`, `ack_code`, `status`).
   - **Unified Correlated Search**: extend `criteria.search` `OR` clause with `ack_target` trace ID, transaction type, control number, and `ack_target` business metadata so searching `LOAD-88412` returns both business docs (`204`/`990`/`214`/`210`) **and** all their `997`s.
   - **Server-Side `ack_statuses` Filter**: filter `outbound_ack_status` (`NONE` maps to `.is_(None)`).
   - Map all fields explicitly in `_row_to_summary` (zero `getattr`/dynamic reflection).
2. **`list_related_transactions(tenant_id: str, trace_id: str) -> RelatedTransactionsResult`**:
   - Reads the active trace's `business_metadata` + linked `ack_receipts`:
     - Resolves the shared correlation key value (`load_number` / `shipment_id` / `po_number`) if present, plus any inbound/outbound `ack_receipts` (`trace_id` / `ack_trace_id`) and explicit `parent_trace_id` links.
     - Executes **one** indexed query over `_build_unified_transactions_cte` filtered to matching correlation keys / ACK trace IDs, ordered `created_at ASC` (capped cleanly, e.g., `limit=50`).

### 4.2 Use Cases & Unified API Endpoints
- **`GetEdiTraceUseCase`** (`apps/edi/packages/edi/src/edi/application/use_cases/trace/get_edi_trace_use_case.py`):
  - When viewing a `997` trace, populate `ack_target` on `EdiTraceDTO` (so the detail header immediately knows what `204`/`850` this `997` acknowledged).
- **New CQRS Read Query Use Case**: `GetRelatedTransactionsUseCase` (`apps/edi/packages/edi/src/edi/application/use_cases/trace/get_related_transactions_use_case.py`, co-located `GetRelatedTransactionsQuery` + `RelatedTransactionsDTO`).
- **HTTP Router** (`core/platform/apps/unified-api/src/unified_api/adapters/inbound/http/edi/routers/transactions.py`):
  - Add `ack_status: list[AckFilterStatus] | None = Query(None)` on `GET /api/v1/tenants/{tenant_id}/edi/transactions`.
  - Add `GET /api/v1/tenants/{tenant_id}/edi/transactions/{trace_id}/related` returning `RelatedTransactionsResponse`.

---

## 5. Frontend Implementation Plan (`apps/edi/packages/ui`)

1. **Types & API Client**:
   - `apps/edi/packages/ui/src/features/transactions/types.ts`: add `FunctionalAckCodeSchema`, `BusinessCorrelationRefSchema`, `TransactionAckSummarySchema`, `TransactionAckTargetSchema`, `RelatedTransactionsResponseSchema`, and `ackStatuses` search param/filter support.
   - `apps/edi/packages/ui/src/features/transactions/api/transactionsApi.ts`: serialize `ack_status` query params and add `useRelatedTransactionsQuery(traceId)` hook.
2. **Formatters** (`apps/edi/packages/ui/src/features/transactions/utils/transactionFormatters.ts`):
   - `formatAckTargetTitle(target)`, `formatAckCodeMeta(code)`, and update `getDetailHeaderTitle(detail, traceId)` to title `997` pages as `997 · Ack for <type> (<ref>)`.
3. **Table Row Cells** (`apps/edi/packages/ui/src/features/transactions/components/TransactionStatusPrimitives.tsx`):
   - `TransactionDocumentCell`: render `ack_target` summary + `Open <source>` link on `997` rows, and render clickable `correlation_ref` thread filter pill (e.g. `Load: LOAD-88412` on `210` / `204`) with `e.stopPropagation()` row-click isolation.
   - `TransactionStatusCell`: render clickable `997 Sent · A` / `997 Pending` / `997 Failed` chip with `e.stopPropagation()`.
4. **Transactions Grid** (`apps/edi/packages/ui/src/features/transactions/components/TransactionsPage.tsx`):
   - Add `Ack Status` `DataTableFacetedFilter`.
   - Wire `onFilterByCorrelation={(refValue) => setSearchInput(refValue)}` and `onTraceClick` callbacks to row cells.
5. **Transaction Detail View** (`apps/edi/packages/ui/src/features/transactions/components/TransactionDetailPage.tsx`):
   - Render `RelatedLifecycleStrip` component right above the pipeline stepper when `relatedTransactions.length > 1` or `detail.ack_target` is present.

---

## 6. Phased Delivery & Quality Gates

1. **Phase 1 — Domain, Extractor & Schema**:
   - Add `load_number` (`B3.B304`) to `X12_210_MAPPING`; add `ack_code` + `acknowledged_control_number` to `AckReceipt` + single tenant migration; add pure domain value objects & tests.
2. **Phase 2 — Read-Model CTE, Related Query & HTTP Router**:
   - Update `SqlAlchemyTransactionQueryRepository` + `GetEdiTraceUseCase` + `GetRelatedTransactionsUseCase` + `transactions.py` router; add narrow PostgreSQL `SAVEPOINT` integration tests (covering `ack_target`, `outbound_ack`, `LOAD` search returning `204` + `997` + `210`, `ack_status` filter, and `list_related_transactions`).
3. **Phase 3 — Frontend Grid & Lifecycle Strip**:
   - Update `types.ts`, `transactionsApi.ts`, formatters, row primitives, `TransactionsPage`, and `TransactionDetailPage` with Vitest unit & component tests.
4. **Quality Gates**:
   - Python: `ruff check`, `tach check`, `mypy` (zero `Any` / `# type: ignore`), `pytest` (unit + narrow Postgres integration via `infra/local/scripts/run_in_test_env.py`).
   - TypeScript: `pnpm oxlint`, `pnpm tsc --noEmit`, `pnpm vitest run`.
