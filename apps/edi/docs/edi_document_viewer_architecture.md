# Gold-Standard Architecture — Soopa EDI Document Viewer (`EdiDocumentViewer`)

> **Status**: Approved Architecture Design (Clean V1 — zero legacy shims)  
> **Scope**: `apps/edi/packages/ui` (`features/edi_document/`, shared across EDI Tool & Transaction Detail, Vitest unit/UI tests) & Standard Dictionaries  
> **Trigger**: Keep Soopa's native `@soopa/ui` presentation while upgrading the *data interpretation layer* to human-readable business clarity: eliminate developer AST wrappers (`Loop loop_S5`, `Loop interchange_ISA`), undecoded qualifiers (`SF`, `CL`, `69`, `PO`), raw dates/times (`260215`, `1525`), EDIFACT `"Unknown Element"` mismatches (`S009.0065`, `C002.1001`), and inverted feature-to-route imports so any user without EDI background reads every X12 or EDIFACT interchange clearly.

---

## 1. Current State & Root-Cause Gap Analysis

Inspecting [`EdiHumanReadableViewer.tsx`](../packages/ui/src/routes/tenant/-components/EdiHumanReadableViewer.tsx), [`useEdiDictionary.ts`](../packages/ui/src/routes/tenant/-components/useEdiDictionary.ts), [`ediErrors.ts`](../packages/ui/src/routes/tenant/-components/ediErrors.ts), [`TransactionDetailArtifacts.tsx`](../packages/ui/src/features/transactions/components/TransactionDetailArtifacts.tsx), and [`x12.json`](../../../core/ucp/apps/dashboard/public/edidescription/x12.json) / [`edifact.json`](../../../core/ucp/apps/dashboard/public/edidescription/edifact.json) identifies **seven concrete architectural and UX gaps**:

1. **Inverted Feature-to-Route Dependency**:
   - [`TransactionDetailArtifacts.tsx`](../packages/ui/src/features/transactions/components/TransactionDetailArtifacts.tsx#L30) imports *upward* from [`routes/tenant/-components/EdiHumanReadableViewer.tsx`](../packages/ui/src/routes/tenant/-components/EdiHumanReadableViewer.tsx).
   - Shared domain helpers [`useEdiDictionary.ts`](../packages/ui/src/routes/tenant/-components/useEdiDictionary.ts) and [`ediErrors.ts`](../packages/ui/src/routes/tenant/-components/ediErrors.ts) sit inside route components instead of a reusable feature module (`features/edi_document/`).
2. **Developer AST Keys Exposed as Headings**:
   - [`EdiHumanReadableViewer.tsx`](../packages/ui/src/routes/tenant/-components/EdiHumanReadableViewer.tsx#L164-L173) prints raw AST keys verbatim (`Loop interchange_ISA`, `Loop group_GS`, `Loop transaction_ST`, `Loop loop_S5`, `Loop loop_N1`) with unbounded left border nesting and no contextual loop titles (`Stop #1 — Complete Load`, `Ship From — BRWY-- St. Louis`).
3. **Missing Explicit Envelope Metadata Contract on Unwrapped `EdiJson` Payloads**:
   - [`edi_tool.tsx`](../packages/ui/src/routes/tenant/edi_tool.tsx) passes a full Bots AST (`interchange_ISA` / `interchange_UNB`), whereas [`TransactionDetailArtifacts.tsx`](../packages/ui/src/features/transactions/components/TransactionDetailArtifacts.tsx#L203) passes unwrapped `activeDoc.payload` without `ISA`/`GS`/`ST` or version fields.
   - [`useEdiDictionary.ts`](../packages/ui/src/routes/tenant/-components/useEdiDictionary.ts#L25-L40) guesses standard/version from raw AST keys and falls back to `x12 / 5011` even when `EdiJsonDetail` / `EdiMessageDetail` already carry `standard`, `format_standard`, `envelope_version`, and `transaction_type`.
4. **Element Labels Exist Without Code/Qualifier Meanings**:
   - [`x12.json`](../../../core/ucp/apps/dashboard/public/edidescription/x12.json) resolves `"F98"` → `"Entity Identifier Code"` and `"F374"` → `"Date/Time Qualifier"`, rendering `"N101 Entity Identifier Code: SF"` and `"G6201 Date/Time Qualifier: 69"` without decoding `SF` = `Ship From`, `CL` = `Complete Load`, `69` = `Scheduled Pick-Up Date`, or `A` = `Accepted`.
5. **EDIFACT Composites & Standalone Tag Elements Resolve as `"Unknown Element"`**:
   - [`EdiHumanReadableViewer.tsx`](../packages/ui/src/routes/tenant/-components/EdiHumanReadableViewer.tsx#L101-L109) matches keys exclusively against `/^[A-Z0-9]+(\d{2})$/`. Bots EDIFACT ASTs emit composite dot-keys and 4-digit UN/EDIFACT tags (`"S001.0001"`, `"S009.0065"`, `"C002.1001"`, `"0062"`, `"0074"`), producing `"Unknown Element"`.
   - [`useEdiDictionary.ts`](../packages/ui/src/routes/tenant/-components/useEdiDictionary.ts#L33-L38) also hardcodes EDIFACT version to `d96a`, and [`edifact.json`](../../../core/ucp/apps/dashboard/public/edidescription/edifact.json#L1292-L1358) contains `"Component 4"`–`"Component 14"` placeholders.
6. **Unformatted Values & Overloaded Cards**:
   - Dates (`20251021`, `260215`) and times (`1525`, `080000`) print verbatim, qualifier-value pairs (`G6201` + `G6202`) render as separate raw boxes, and bright `bg-emerald-500/10` headers add visual noise with no **Business View | Show EDI Codes** toggle.
7. **Duplicated Static Dictionaries Across Workspaces**:
   - Duplicate `public/edidescription/{x12,edifact}.json` files exist in both [`apps/edi/packages/ui/public/edidescription`](../packages/ui/public/edidescription) and [`core/ucp/apps/dashboard/public/edidescription`](../../../core/ucp/apps/dashboard/public/edidescription).

---

## 2. System Topology & Data Flow

```mermaid
flowchart LR
    A1["EDI Tool Route (edi_tool.tsx)<br/>Full Bots AST + Validation Errors"] --> B
    A2["Transaction Detail (TransactionDetailArtifacts.tsx)<br/>EdiJson.payload + standard/version/transactionType"] --> B

    subgraph B["features/edi_document (Shared Clean V1 Module)"]
        direction TB
        C1["useStandardDictionary()<br/>Lazy code-split X12 / EDIFACT JSON"] --> D["interpretEdiDocument()<br/>Pure AST/EdiJson Adapter"]
        C2["qualifierRegistry + valueFormatters + elementResolver + constants"] --> D
        C3["ediErrors (groupValidationErrors)"] --> D
        D --> E["InterpretedDocumentModel<br/>Interchange / Group / Transaction Overviews"]
        E --> F["EdiDocumentViewer<br/>Adaptive Breadcrumb + Drill-Down Pages + Filter/EDI Codes"]
    end
```

---

## 3. Gold-Standard Product & UX Design (Adaptive 3-Level Drill-Down + Plain-English Business Data)

Keep **Soopa's native `@soopa/ui` presentation** (neutral shadcn/Tailwind tables, shaded section headers, semantic `--status-*` tokens fitting both the narrow EDI Tool output pane and the wide Transaction Detail tab), while presenting **data** with clean adaptive drill-down (zero left sidebar):

- **Smart Initial Landing (`resolveInitialDocumentSelection`)**:
  - **2+ Functional Groups**: lands on **Interchange Information + Groups** table (`Control Number | Transaction Type | Date | Time | Sender ID | Receiver ID`).
  - **1 Functional Group with 2+ Transactions** (e.g., multi-ST `204`): lands on **Functional Group Information + Transactions** table (`Control Number | Document Type`) so each `ST` drills cleanly instead of stacking headers separately.
  - **1 Transaction** (or unwrapped `EdiJson` without envelopes): lands directly on the **Transaction Document** (`Title`, summary highlights strip inside the transaction, `General Information`, side-by-side `Parties`, collapsible Loops).
  - **2-Level EDIFACT** (`UNB → UNH` without `UNG`): skips the middle Group breadcrumb cleanly (`Interchange › Message`).

```text
+-------------------------------------------------------------------------------+
| [Filter fields, values, stops, parties...]                   [Show EDI Codes] |
| Interchange > Group (SM) > 204 Load Tender                                    |
+-------------------------------------------------------------------------------+
| Load Tender                                                                   |
| Shipment ID: 30773883   Purpose: Original   Carrier: TOHL   Stops: 1         |
+-------------------------------------------------------------------------------+
| General Information                                                           |
| Motor Carrier Shipment Information:                                           |
|   Standard Carrier Alpha Code : TOHL                                          |
|   Shipment Identification Number : 30773883                                   |
|   Shipment Method of Payment : Defined                                        |
|                                                                               |
| Shipper:                                  Consignee:                          |
|   Acme Shipper                              Beta Consignee                    |
|   100 Main St                               200 Oak Ave                       |
|   CHICAGO, IL 60601                         DALLAS, TX 75201                  |
|                                                                               |
| ▾ Stop #1 — Complete Load                                                     |
|   Date/Time:                                                                  |
|     Scheduled Pick-Up Date : Feb 15, 2026 · 11:00 AM LT                       |
|   Ship From:                                                                  |
|     BRWY-- St. Louis · 2814 S SECOND ST, ST LOUIS, MO 63118                   |
+-------------------------------------------------------------------------------+
```

### Five Core Rules for Human Readability

1. **Per-Transaction Highlights Inside Transaction View**:
   - Supports single-document `EdiJson` payloads and multi-transaction interchanges (`interchange_ISA` / `interchange_UNB` containing multiple `ST` / `UNH` messages).
   - Synthesizes concise summary highlights via an Open-Closed registry (`DOCUMENT_SUMMARY_EXTRACTORS: Record<string, DocumentSummaryExtractor>`) keyed by transaction type (`204`, `850`, `810`, `997`, `999`, `APERAK`, `ORDERS`, `INVOIC`, `DESADV`, `CONTRL`) with a generic fallback.
   - Pure [`EDI_DOC_TYPE_LABELS`](../packages/ui/src/features/edi_document/constants.ts) lives inside `features/edi_document/` (shared downward with `features/transactions/constants.ts`) — **no per-document-type dictionaries required**, because X12/EDIFACT segments and qualifiers are standard-wide.
2. **Plain-English Business Headings**:
   - Never expose raw AST keys (`Loop interchange_ISA`, `Loop loop_S5`). Synthesize contextual headings from segment contents:

   | Raw AST Key | Legacy Label | Interpreted Soopa Heading |
   |---|---|---|
   | `interchange_ISA` | `Loop interchange_ISA` | `Interchange · PARTNER → SOOPAEDI · #000000001` |
   | `group_GS` | `Loop group_GS` | `Functional Group · 204 Load Tender · #1` |
   | `transaction_ST` | `Loop transaction_ST` | `Transaction #0001 · 204 Load Tender` |
   | `loop_S5` (`S501=1, S502=CL`) | `Loop loop_S5` | `Stop #1 — Complete Load` |
   | `loop_N1` (`N101=SF, N102=BRWY...`) | `Loop loop_N1` | `Ship From — BRWY-- St. Louis` |
   | `loop_N1` (`N101=CN, N102=WSLR...`) | `Loop loop_N1` | `Consignee — WSLR-- C L Distributing` |
   | `loop_L5` (`L501=1, L502=...`) | `Loop loop_L5` | `Item #1 — 24/1 AM BTY CR CKN` |
   | `loop_PO1` / `loop_LIN` | `Loop loop_PO1` | `Line Item #1 · Qty 24 EA` |

3. **Business View vs. Show EDI Codes Toggle**:
   - **Business View (default)**: Tucks transport envelopes (`ISA`, `GS`, `ST`, `SE`, `GE`, `IEA`, `UNB`, `UNG`, `UNH`, `UNT`, `UNZ`) into a subtle metadata line, combines party address segments cleanly (`N1`/`N3`/`N4`/`G61`), and pairs qualifier + value tuples into single natural entries (`Ship Not Before: Feb 15, 2026` instead of `Date/Time Qualifier: 37` + `Date: 20251021`).
   - **Show EDI Codes**: Reveals envelope sections, raw segment tags (`S5`, `N1`, `BGM`), element codes (`N101`, `S009.0065`), and wire values (`S5*1*CL~`) beside every plain-English description.
4. **Standard-Wide Qualifier Decoding & Value Formatting**:
   - Coded values decode inline (`SF` → `Ship From`, `CL` → `Complete Load`, `69` → `Scheduled Pick-Up Date`, `A` → `Accepted`), dates/times format cleanly (`260215` → `Feb 15, 2026`, `1525` → `3:25 PM`), and empty fields stay hidden unless carrying validation errors.
5. **Quick In-Document Search & Inline Validation Callouts**:
   - Filter matches labels, decoded meanings, segment IDs, values, or errors (`"St. Louis"`, `"30773883"`, `"Missing"`), highlighting segment and element errors inline with `--status-critical-*` semantic tokens.

---

## 4. Clean V1 Architecture & Module Design (`features/edi_document/`)

Replace `EdiHumanReadableViewer.tsx` cleanly by consolidating all document interpretation, dictionary loading, and validation error grouping under `apps/edi/packages/ui/src/features/edi_document/` so routes depend strictly downward on features.

### 4.1 Module Structure

```text
apps/edi/packages/ui/src/features/edi_document/
├── constants.ts                    # Pure EDI document & message type display labels (shared downward)
├── types.ts                        # Immutable discriminated InterpretedDocumentModel, 3-level Overviews & props
├── jsonHelpers.ts                  # Shared pure JSON record/coercion & AST envelope unwrap helpers
├── astDetection.ts                 # Standard/version detection, segment shape detection & party group predicates
├── ediErrors.ts                    # Relocated & cleanly typed Bots validation error parser (from routes/)
├── ediErrors.test.ts               # Unit tests for Bots validation error parsing & coordinate grouping
├── useStandardDictionary.ts        # Lazily loads code-split X12/EDIFACT JSON with in-flight deduplication
├── qualifierRegistry.ts            # Standard-wide X12 & EDIFACT code tables (F98, F163, F353, F374, F128, F715, 1001, 2005, 3035)
├── valueFormatters.ts              # Pure date (YYMMDD/CCYYMMDD), time (HHMM/HHMMSS) & EDIFACT DTM formatters
├── elementResolver.ts              # Uniform X12 positional (XX01) + EDIFACT composite (S009.0065, C002.1001, 0062) resolver
├── fieldPairing.ts                 # Pure segment node builder + qualifier-value date/reference pairing
├── partyExtractor.ts               # Pure X12 loop_N1 & EDIFACT loop_NAD party summary synthesizer
├── summaryExtractors.ts            # Open-Closed registry DOCUMENT_SUMMARY_EXTRACTORS (204, 850, 810, 997, generic)
├── overviewBuilder.ts              # 3-level Interchange/Group/Transaction overview builders & initial selection resolver
├── interpretEdiDocument.ts         # Slim pure orchestrator assembling InterpretedDocumentModel in a single pass
├── dictionaries/
│   ├── x12.json                    # Canonical X12 standard dictionary (single source of truth, code-split via dynamic import)
│   └── edifact.json                # Cleaned EDIFACT dictionary (UN/EDIFACT tag/composite labels + normalized field labels)
├── ediDocument.test.ts             # Pure Vitest unit tests (zero DOM/fetch mocks)
├── MetadataInfoSection.tsx         # Shared shaded header bar + aligned Key : Value metadata rows
├── InterchangeOverviewPage.tsx     # Level 1 view: Interchange Information + @soopa/ui Groups/Messages table
├── FunctionalGroupOverviewPage.tsx # Level 2 view: Functional Group Information + @soopa/ui Transactions table
├── PartyColumnsGrid.tsx            # Side-by-side Party columns (Shipper | Consignee | Ship From | Bill-To)
├── TransactionDocumentPage.tsx     # Level 3 view: Document title, summary highlights, General Information, Parties & Loops
├── DocumentSummaryHighlights.tsx   # Compact plain-English transaction highlights strip
├── DocumentSectionCard.tsx         # Flat SegmentRowsView, collapsible loops & Search filtering
├── EdiDocumentViewer.tsx           # Public shared viewer (Toolbar + Clickable Breadcrumb + Adaptive Page Data)
└── EdiDocumentViewer.test.tsx      # UI integration tests (3-level drill-down, EDIFACT 2-level, Business vs Show EDI Codes)
```

### 4.2 Explicit Contracts (`types.ts`)

Both callers pass an explicit, uniform prop contract so unwrapped `EdiJson` documents never guess standard/version from missing envelopes:

```ts
export type EdiDocumentStandard = 'X12' | 'EDIFACT';

export interface EdiDocumentMetadataHint {
  readonly standard?: string | null;         // e.g. 'x12', 'edifact', 'EDI'
  readonly version?: string | null;          // e.g. '004010', '003040', 'D96A'
  readonly transactionType?: string | null;  // e.g. '204', '997', 'ORDERS'
}

export interface EdiDocumentViewerProps {
  readonly data: Record<string, unknown> | readonly unknown[] | null | undefined;
  readonly validationErrors: readonly string[];
  readonly metadata?: EdiDocumentMetadataHint;
}
```

And strong discriminated model types keep UI rendering purely declarative:

```ts
export interface InterpretedField {
  readonly elementKey: string;            // e.g. "N101", "S009.0065", "0062"
  readonly label: string;                 // Human business label (paired qualifier title or field name)
  readonly rawValue: string;
  readonly displayValue: string;          // Decoded/formatted display (e.g. "Ship From", "Feb 15, 2026")
  readonly rawCodeHint: string | null;    // Subtle wire token when Show EDI Codes is enabled
  readonly errors: readonly ParsedEdiError[];
}

export interface DocumentSegmentNode {
  readonly kind: 'segment';
  readonly id: string;
  readonly tag: string;
  readonly title: string;
  readonly rawPreview: string;            // Deterministic wire preview (e.g. "S5*1*CL~")
  readonly isEnvelope: boolean;
  readonly fields: readonly InterpretedField[];
  readonly pairedFields: readonly InterpretedField[];       // Qualifier-paired business rows
  readonly segmentErrors: readonly ParsedEdiError[];
  readonly totalErrorCount: number;
}

export interface DocumentGroupNode {
  readonly kind: 'group';
  readonly id: string;
  readonly rawKey: string;
  readonly groupType: 'interchange' | 'functional_group' | 'transaction' | 'loop';
  readonly title: string;                 // e.g. "Stop #1 — Complete Load"
  readonly subtitle: string | null;
  readonly badge: string | null;
  readonly isEnvelope: boolean;
  readonly nestedParties: readonly PartySummary[]; // Precomputed nested loop_N1 / loop_NAD summaries
  readonly children: readonly DocumentNode[];
  readonly totalErrorCount: number;
}

export type DocumentNode = DocumentGroupNode | DocumentSegmentNode;

export interface TransactionDocumentSummary {
  readonly id: string;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly transactionType: string | null;
  readonly controlNumber: string | null;
  readonly documentTitle: string;         // From EDI_DOC_TYPE_LABELS or fallback
  readonly highlights: readonly { readonly label: string; readonly value: string }[];
}

export interface InterpretedDocumentModel {
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly parsedErrors: readonly ParsedEdiError[];
  readonly summaries: readonly TransactionDocumentSummary[];
  readonly interchanges: readonly InterchangeOverview[];
  readonly transactions: readonly TransactionOverview[];
  readonly nodes: readonly DocumentNode[];
  readonly totalErrorCount: number;
}
```

### 4.3 Eliminating Dictionary Drift (Single Source of Truth)

Replace the dual `public/edidescription/{x12,edifact}.json` setup across [`apps/edi/packages/ui/public/edidescription`](../packages/ui/public/edidescription) and [`core/ucp/apps/dashboard/public/edidescription`](../../../core/ucp/apps/dashboard/public/edidescription) with **one canonical copy inside `features/edi_document/dictionaries/`**:

- Enable `"resolveJsonModule": true` in [`apps/edi/packages/ui/tsconfig.app.json`](../packages/ui/tsconfig.app.json) and load base dictionaries lazily via dynamic ESM `import('./dictionaries/x12.json')` / `import('./dictionaries/edifact.json')` (already supported cleanly by [`tsup.config.ts`](../packages/ui/tsup.config.ts) `splitting: true` and Vite code splitting).
- Benefits:
  1. Zero duplicated `public/edidescription/` directories in the monorepo.
  2. Works identically across [`@soopa/edi-ui`](../packages/ui), [`@soopa/dashboard`](../../../core/ucp/apps/dashboard), and offline Vitest tests without needing HTTP server fixtures.
  3. Zero initial-bundle penalty because X12 (~300 KB JSON) / EDIFACT chunks load asynchronously on first document view and cache in module scope with in-flight request deduplication.
- Enrich `edifact.json` so UN/EDIFACT service/data element keys (`0001`, `0062`, `0065`, `0074`, `S009.*`, `C002.*`, etc.) resolve directly from `dictionaries/edifact.json` without duplicate fallback tables in `elementResolver.ts`, and update `useStandardDictionary.ts` to inspect `UNH` (`S009.0052` + `S009.0054`) or explicit `metadata.version` rather than hardcoding `d96a` (falling back safely to an empty dictionary + warning banner if chunk loading ever fails).

---

## 5. Clean V1 Implementation Plan & Quality Gates

1. **Dictionary Consolidation & EDIFACT Enrichment (`Phase 1`)**:
   - Move canonical `{x12,edifact}.json` into `apps/edi/packages/ui/src/features/edi_document/dictionaries/`, enable `"resolveJsonModule": true`, normalize `"- Component N"` placeholders in `edifact.json`, and remove redundant `public/edidescription/` copies after cutover.
2. **Pure Domain Modules via TDD (`Phase 2`)**:
   - Write failing Vitest unit tests first (`ediDocument.test.ts`) covering X12 (`204`, `850`, `997`), multi-transaction batch interchanges, unwrapped `EdiJson` payloads with `metadata` hints, EDIFACT (`ORDERS`, `APERAK`, `CONTRL`) composite keys, date/time formatting, qualifier pairing (`G62`, `N9`, `L11`), and validation error injection.
   - Implement `constants.ts`, `jsonHelpers.ts`, `types.ts`, `ediErrors.ts`, `qualifierRegistry.ts`, `valueFormatters.ts`, `elementResolver.ts`, `summaryExtractors.ts`, and `interpretEdiDocument.ts`.
3. **Soopa UI Components & Clean V1 Cutover (`Phase 3`)**:
   - Build `MetadataInfoSection.tsx`, `InterchangeOverviewPage.tsx`, `FunctionalGroupOverviewPage.tsx`, `PartyColumnsGrid.tsx`, `TransactionDocumentPage.tsx`, `DocumentSummaryHighlights.tsx`, `DocumentSectionCard.tsx`, and `EdiDocumentViewer.tsx` strictly with `@soopa/ui` primitives and semantic tokens.
   - Update call sites:
     - [`edi_tool.tsx`](../packages/ui/src/routes/tenant/edi_tool.tsx) passes `data`, `validationErrors`, and detected `metadata`.
     - [`TransactionDetailArtifacts.tsx`](../packages/ui/src/features/transactions/components/TransactionDetailArtifacts.tsx) passes `activeDoc.payload`, `[]`, and `metadata: { standard: activeDoc.standard ?? msg?.format_standard, version: msg?.envelope_version, transactionType: activeDoc.transaction_type ?? msg?.transaction_type }`.
   - Delete legacy [`EdiHumanReadableViewer.tsx`](../packages/ui/src/routes/tenant/-components/EdiHumanReadableViewer.tsx), [`useEdiDictionary.ts`](../packages/ui/src/routes/tenant/-components/useEdiDictionary.ts), [`ediErrors.ts`](../packages/ui/src/routes/tenant/-components/ediErrors.ts), and `ediErrors.test.ts` from `routes/tenant/-components/` cleanly.
4. **Verification Gates (`Phase 4`)**:
   - `pnpm --filter @soopa/edi-ui lint` (`oxlint`, 0 errors)
   - `pnpm --filter @soopa/edi-ui typecheck` (`tsc --noEmit`)
   - `pnpm --filter @soopa/edi-ui test` (`vitest run`)
   - `pnpm --filter @soopa/edi-ui build` (`tsup`)
   - `pnpm --filter @soopa/dashboard lint && pnpm --filter @soopa/dashboard typecheck`
