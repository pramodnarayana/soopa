# Canonical Business JSON Architecture for Logistics EDI

> **Status**: Target Architecture & Implementation Blueprint (Clean V1 — zero legacy shims)  
> **Scope**: `apps/edi/packages/edi/src/edi/domain/canonical/` (`schemas/`, `mappers/`, `envelope.py`, `x12_codes.py`, `registry.py`), `apps/edi/packages/edi/src/edi/domain/metadata/extractors.py`, `apps/edi/packages/edi/src/edi/domain/transaction/enums.py`, `apps/edi/packages/edi/src/edi/application/use_cases/`, `apps/edi/packages/edi/src/edi/core/pipeline/metadata_extractor.py`, `apps/edi/packages/edi/src/edi/core/grammar/`, and `apps/edi/packages/ui/src/features/edi_document/interpretBusinessJson.ts`  
> **Prerequisite Foundation**: Built on the dual-table (`edi_json` + `business_json`) pipeline design in [canonical_business_json_architecture.md](./canonical_business_json_architecture.md), where `LoadTender204` (`X12 204`) is currently the sole active schema and mapper.

---

## 1. Purpose & Non-Negotiable Engineering Laws

The `business_json` dual-table pipeline, `CanonicalMapperRegistry`, and `BusinessJson` persistence layer are already live in `apps/edi`, but only `X12 204` (`load_tender`) is currently implemented. Without mappers for the rest of the Logistics EDI suite (`990`, `214`, `210`, `997`/`999`/`CONTRL`, `856`/`DESADV`, `940`/`945`, `304`/`315`), any multi-step transportation or warehouse flow hits `MapperNotRegistered` on non-204 documents.

Every schema, mapper, and pipeline update under this specification MUST uphold these invariants:

1. **Generic `business_json` Storage Only**: Store all Logistics Business JSON documents inside the single tenant Data Plane `business_json` table (`1 row = 1 doc` via `doc_index`), discriminated by `document_type`, `schema_version`, `standard`, and `transaction_type`. Never create per-transaction PostgreSQL tables.
2. **Pure Domain Layer (`domain/canonical/`)**: Schemas (`@dataclass(frozen=True, kw_only=True)`) and mappers contain zero SQLAlchemy, FastAPI, Bots parser, or AWS imports, conforming to `/tach.toml`.
3. **Zero Type Suppressions or Dynamic Reflection**: Zero `typing.Any`, zero `# type: ignore`, and zero `getattr()` fallback masking. Parse wire AST and Business JSON inputs strictly via typed helpers returning `Result[T, CanonicalMappingError]`.
4. **Protocol-Pure Bots Engine**: Grammars under `core/grammar/x12/` and `core/grammar/edifact/` remain strictly EDI wire AST specifications and never import `domain/canonical/`.
5. **100% Pure Business Vocabulary (Zero EDI Wire/Extension Leakage)**: Aligned with [test_x12_204_canonical_mapper.py](../packages/edi/tests/unit/domain/canonical/test_x12_204_canonical_mapper.py) (`_FORBIDDEN_EDI_KEYS`), `business_json` NEVER carries `extensions`, `*_extra`, or raw `*_code` bags. Lossless wire-syntax fidelity lives inside `edi_json` (the Bots AST row); `business_json` models supported business fields cleanly with zero wire leakage.
6. **Readable Business Labels + Wire-Code Parity**: Wire qualifiers are mapped bidirectionally through immutable `CodeLookup` tables (`x12_codes.py` / `edifact_codes.py`) supporting both human-readable business names and raw EDI codes on outbound ingestion, persisting the canonicalized `mapped.payload` so stored rows remain uniform across inbound and outbound flows.
7. **Unified UI Strategy Dispatch**: `interpretBusinessJson.ts` MUST dispatch rendering by `document_type` rather than hardcoding `LoadTender204` fields (`shipment_id`, `stops`).

---

## 2. Logistics EDI Coverage Matrix

| Priority | Standard | Transaction(s) | `document_type` | Root Aggregate / DTO | Primary Business Role | Current State |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Baseline** | `x12` | `204` (`3040`, `4010`, `5010`) | `load_tender` | `LoadTender204` | Motor Carrier Load Tender | **Implemented** |
| **Phase 1** | `x12` | `990` (`3040`, `4010`) | `load_tender_response` | `LoadTenderResponse990` | Tender Accept / Decline / Conditional | **Planned** |
| **Phase 2** | `x12` / `edifact` | `214` (`3040`, `4010`), `IFTSTA` (`D96A`–`D24A`) | `shipment_status` | `ShipmentStatus` | Carrier Check-Call / Transit Milestones | **Planned** |
| **Phase 3** | `x12` / `edifact` | `210` (`3040`, `4010`), `IFTMCS` / `INVOIC` | `freight_invoice` | `FreightInvoice` | Freight Billing, Accessorials & POD | **Planned** |
| **Phase 4** | `x12` / `edifact` | `997`, `999`, `CONTRL` | `functional_ack` | `FunctionalAck` | Group & Transaction Protocol Acknowledgment | **Planned** |
| **Phase 5** | `x12` / `edifact` | `856`, `DESADV` (`D96A`–`D24A`) | `ship_notice` | `ShipNotice` | Hierarchical ASN (Shipment → Order → Pack → Item) | **Planned** |
| **Phase 6** | `x12` | `940`, `945` | `warehouse_shipping_order`, `warehouse_shipping_advice` | `WarehouseShippingOrder940`, `WarehouseShippingAdvice945` | 3PL Warehouse Pick & Ship Instructions / Confirmation | **Planned** |
| **Phase 7** | `x12` / `edifact` | `304`, `315`, `IFTMIN` | `ocean_shipping_instruction`, `container_status`, `transport_instruction` | `OceanShippingInstruction304`, `ContainerStatus315`, `TransportInstruction` | Ocean Bill of Lading & Container Event Status | **Planned** |

### Multi-Standard & Multi-Version Disambiguation Contract ([`registry.py`](../packages/edi/src/edi/domain/canonical/registry.py))

Currently, `CanonicalMapperRegistry._by_doc_key` stores a single mapper (`dict[tuple[str, EdiStandard], CanonicalDocumentMapper]`), which silently overwrites earlier registrations if two transactions share `(document_type, standard)` (for example `X12 997` and `X12 999` under `functional_ack`).

**Required Registry Upgrade (Phase 4 prerequisite):**
1. Change `_by_doc_key` to `dict[tuple[str, EdiStandard], list[CanonicalDocumentMapper]]`.
2. Update `_resolve_mapper_for_business_json()`:
   - `(standard, transaction_type)` resolves uniquely via `_by_txn_key`.
   - `(document_type, standard)` without `transaction_type` succeeds ONLY when `len(_by_doc_key[(doc, std)]) == 1`; if multiple transaction types exist for that pair (`997` vs `999`), fail closed with `CanonicalMappingError.invalid_schema` instructing callers to provide `transaction_type`.
   - Single-standard, single-transaction documents (`load_tender`, `load_tender_response`) resolve unambiguously by `document_type` alone when `standard` and `transaction_type` are omitted.
3. Expand [`EdiTransactionType`](../packages/edi/src/edi/domain/transaction/enums.py) cleanly to include `856`, `940`, `945`, `304`, `315`, `DESADV`, `IFTSTA`, `IFTMIN`, `IFTMCS`, and `INVOIC`.

---

## 3. End-to-End Logistics Lifecycle & Canonical Document Flow

```mermaid
flowchart LR
    T204["X12 204<br/>load_tender"] -->|"Carrier decision"| T990["X12 990<br/>load_tender_response"]
    T990 -->|"Accepted tender"| T214["X12 214 / IFTSTA<br/>shipment_status"]
    T204 -->|"3PL pick instruction"| T940["X12 940<br/>warehouse_shipping_order"]
    T940 -->|"3PL ship confirmation"| T945["X12 945<br/>warehouse_shipping_advice"]
    T945 -->|"ASN emitted"| T856["X12 856 / DESADV<br/>ship_notice"]
    T214 -->|"Delivered + POD"| T210["X12 210<br/>freight_invoice"]
    T204 & T990 & T214 & T210 & T856 -.->|"Syntax receipt"| ACK["X12 997 / 999 / CONTRL<br/>functional_ack"]
```

---

## 4. Shared Domain Envelope & Value Objects (`domain/canonical/`)

### 4.1 Existing Reusable Value Objects ([`envelope.py`](../packages/edi/src/edi/domain/canonical/envelope.py))

All new Logistics schemas MUST compose the existing immutable value objects directly using their exact signatures:
- `LocationIdentification(type, value)` (`N103`/`N104` or `NAD C082`)
- `Address(lines, city, state, postal_code, country)` (`N2`/`N3`/`N4` or `NAD`)
- `ContactInfo(role, name, channel, value)` (`G61` / `PER` or `CTA`/`COM`)
- `Party(role, name, identification, address, contacts)` (`loop_N1` or `loop_NAD`)
- `DateEvent(event, date, time, time_type, timezone)` (`G62` / `DTM`)
- `Reference(type, value, description)` (`N9` / `L11` / `REF` / `RFF`)
- `Note(type, text)` (`NTE` / `K1` / `FTX`)
- `WeightQuantity(value, unit, type)` and `VolumeQuantity(value, unit)`

### 4.2 New Shared Value Objects & Bots Helpers to Extract into `envelope.py`

Extract the following frozen value objects and helpers into `envelope.py` and replace `Equipment204` in `LoadTender204` directly with `EquipmentRef` (Clean V1 — delete `Equipment204` without compatibility aliases):

```python
@dataclass(frozen=True, kw_only=True)
class MoneyAmount:
    """Exact decimal string monetary value preserving trailing zeros across financial documents."""

    amount: str                  # Validated finite Decimal string, e.g. "1425.50"
    currency: str | None = None  # ISO 4217 code, e.g. "USD", "CAD"

@dataclass(frozen=True, kw_only=True)
class EquipmentRef:
    """Shared transport equipment & container identifier (`N7`/`M7`, `MS2`, `TD3`, `EQD`)."""

    initial: str | None = None
    number: str
    equipment_type: str | None = None
    length: float | None = None
    owner_scac: str | None = None
    weight: WeightQuantity | None = None
    volume: VolumeQuantity | None = None
    seal_numbers: tuple[str, ...] = ()

@dataclass(frozen=True, kw_only=True)
class MeasureQuantity:
    """Generic physical measurement (`MEA`, `L4` dimensions)."""

    qualifier: str | None = None
    value: float
    unit: str | None = None
    attribute: str | None = None

@dataclass(frozen=True, kw_only=True)
class TransportRouteLeg:
    """Carrier routing & transit mode leg (`R3`, `MS3`, `TD5`, `W66`, `W27`, `TDT`)."""

    sequence: str | None = None
    carrier_scac: str | None = None
    routing_method: str | None = None
    city: str | None = None
    state: str | None = None
    service_level: str | None = None
    transit_direction: str | None = None
```

#### Critical Shared Parser/Encoder Invariants
- **`MoneyAmount` (`1:1` Decimal Mapping — No `100×` Rescaling):** Bots [inmessage.py](../packages/edi/src/edi/core/bots/domain/inmessage.py) and [outmessage.py](../packages/edi/src/edi/core/bots/domain/outmessage.py) already handle X12 `N2` (`bformat="I"`, `decimals=2`) fixed-decimal shifting between raw wire X12 and the Bots AST (`"142550"` on wire ↔ `"1425.50"` in Bots AST). Canonical mappers MUST NOT divide or multiply `B307`, `L305`, or `L104` by `100`; validate `Decimal(amount)` is finite and map `1:1` with the Bots AST decimal string.
- **Bots `segment` vs `loop_<SEG>` Polymorphism (`opt_loop_or_segment_list`):** Bots [`Node.to_dict()`](../packages/edi/src/edi/core/bots/domain/node.py) emits key `"loop_<SEG>"` when a node has children and bare `"<SEG>"` when it has none. Add `opt_loop_or_segment_list(container: JsonDict, seg_id: str) -> list[JsonDict]` in `envelope.py` that merges both `"loop_{seg_id}"` entries and bare `"{seg_id}"` entries (wrapping a bare leaf dict as `[{seg_id: item}]` so callers inspect child segments uniformly regardless of optional child presence).
- **Strict Envelope Header Helper:** Validate `schema_version`, `document_type`, `standard`, `transaction_type`, and optional `standard_version` consistently via a shared `parse_canonical_envelope(...)` helper in `envelope.py`.

---

## 5. Bidirectional Code Tables (`x12_codes.py` & `edifact_codes.py`)

Extend [`x12_codes.py`](../packages/edi/src/edi/domain/canonical/x12_codes.py) (and add `edifact_codes.py` when implementing EDIFACT mappers) using `CodeLookup.build(..., aliases=...)` so Business JSON accepts readable labels and raw EDI codes interchangeably while preserving wire fidelity:

| Table Constant | Segments Covered | Key Codes / Labels |
| :--- | :--- | :--- |
| `TENDER_ACTIONS` | `B104` (`990`) | `"A": "Accept"`, `"D": "Decline"`, `"R": "Counter / Resubmit"` |
| `DECLINE_REASONS` | `V901`/`V908` (`990`), `AT702` (`214`) | `"NA": "Normal Appointment"`, `"NS": "No Show"`, `"EQ": "Equipment Unavailable"`, `"RC": "Rate Conflict"`, `"TM": "Transit Time"` |
| `SHIPMENT_STATUS_EVENTS` | `AT701` (`214`), `STS C555` (`IFTSTA`), `V901` (`315`) | `"AF": "Carrier Departed Pick-up Location"`, `"X3": "Arrived at Pick-up Location"`, `"CP": "Completed Loading"`, `"X1": "Arrived at Delivery Location"`, `"D1": "Completed Unloading"`, `"NS": "Normal Status"` |
| `SHIPMENT_STATUS_REASONS` | `AT702` (`214`) | `"NS": "Normal Status"`, `"AI": "Mechanical Breakdown"`, `"BD": "Border Delay"`, `"T1": "Traffic"`, `"WE": "Weather"`, `"HB": "Hold Billing"` |
| `APPOINTMENT_STATUS_CODES` | `AT703` (`214`) | `"AA": "Pick-up Appointment"`, `"AB": "Delivery Appointment"`, `"AG": "Estimated Delivery"` |
| `FREIGHT_RATE_QUALIFIERS` | `L104` (`210`) | `"FR": "Flat Rate"`, `"PM": "Per Mile"`, `"CW": "Per Hundred Weight"`, `"PU": "Per Unit"`, `"PC": "Percentage"` |
| `SPECIAL_CHARGE_CODES` | `L108` (`210`) | `"FUE": "Fuel Surcharge"`, `"DET": "Detention"`, `"LUM": "Lumper"`, `"STP": "Stop-off Charge"`, `"LIN": "Linehaul"`, `"DSC": "Discount"` |
| `ACK_STATUS_CODES` | `AK501`, `IK501`, `AK901` (`997`/`999`) | `"A": "Accepted"`, `"E": "Accepted with Errors"`, `"P": "Partially Accepted"`, `"R": "Rejected"`, `"M": "Rejected (MAC Failure)"` |
| `HL_LEVEL_CODES` | `HL03` (`856`) | `"S": "Shipment"`, `"O": "Order"`, `"T": "Tare / Pallet"`, `"P": "Pack / Carton"`, `"I": "Item"` |
| `WAREHOUSE_ORDER_ACTIONS` | `W0501` (`940`) | `"N": "Original Order"`, `"F": "Cancel"`, `"R": "Replace"` |
| `WAREHOUSE_ADVICE_ACTIONS` | `W0601` (`945`) | `"J": "Original Confirmation"`, `"F": "Confirmation Complete"` |

---

## 6. Transaction Schema & Bidirectional AST Mapper Specifications

### 6.1 X12 990 — Response to a Load Tender (`load_tender_response`)

- **Bots Grammars**: Verified in [`990004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/990004010.py) and `3040/990003040.py`.
- **Bots AST Root Segments & Loops**:
  - Header: `B1` (`MIN 1`), `N9` (`0..1`), `G62` (`0..6`), `N7` (`0..1`), `L9` (`0..40` charge details), `V9` (`0..10` event/decline codes), `K1` (`0..10` remarks)
  - Optional Stop Loop: `loop_S5` / `S5` (`S5` -> `N9`, `G62`, `K1`)
- **Domain Aggregate**: `LoadTenderResponse990` in `schemas/load_tender_response_990.py`
  - **Required fields**: `carrier_scac` (`B101`), `shipment_id` (`B102`), `action` (`B104` via `TENDER_ACTIONS`)
  - **Optional fields**: `response_date` (`B103` ISO date), `references: tuple[Reference, ...]` (`N9`), `dates: tuple[DateEvent, ...]` (`G62`), `equipment: EquipmentRef | None` (`N7`), `charge_details: tuple[TenderChargeDetail990, ...]` (`L9`), `events: tuple[TenderResponseEvent990, ...]` (`V9`), `notes: tuple[Note, ...]` (`K1`), `stop_responses: tuple[StopResponse990, ...]` (`loop_S5`/`S5`)
- **Indexed `search_metadata`**:
  - `load_number`: `shipment_id`
  - `business_reference`: `shipment_id`
  - `carrier_scac`: `carrier_scac`
  - `tender_decision`: normalized action code (`A` / `D` / `R`)

```json
{
  "schema_version": "1.0",
  "document_type": "load_tender_response",
  "standard": "x12",
  "transaction_type": "990",
  "standard_version": "004010",
  "shipment_id": "30773883",
  "carrier_scac": "TOHL",
  "action": "Accept",
  "response_date": "2026-12-14",
  "references": [{ "type": "Reference Identification", "value": "PRO-99102" }],
  "notes": [{ "type": "Remark", "text": "Driver assigned for 08:00 pickup" }]
}
```

---

### 6.2 X12 214 & EDIFACT IFTSTA — Shipment Status (`shipment_status`)

- **Bots Grammars**:
  - X12: [`214004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/214004010.py) and `3040/214003040.py`
  - EDIFACT: [`IFTSTAD01BUN.py`](../packages/edi/src/edi/core/grammar/edifact/D01B/IFTSTAD01BUN.py) (plus `D96A`–`D24A`)
- **X12 214 Bots AST Structure & Polymorphism**:
  - Header: `B10` (`B1001` reference_id / PRO, `B1002` shipment_id, `B1003` carrier_scac, `B1004` date, `B1005` inquiry_type), `L11` (`004010+`) / `N9` (`003040`), `MAN`, `K1`, `loop_N1`/`N1`, `MS3`
  - Detail Group `loop_LX`/`LX`:
    - `loop_AT7`/`AT7` (parsed via `opt_loop_or_segment_list`): `AT7` (shipment status `AT701`, reason `AT702`, appt status `AT703`, appt reason `AT704`, date `AT705`, time `AT706`, tz `AT707`), optional `MS1` (city/state/country or lat/lon), optional `MS2` (equipment owner + number)
    - `L11` / `N9`, `MAN`, `Q7` (lading exception qty/reason), `K1`, `AT5`, `AT8` (weight/pieces/volume)
    - `loop_CD3`/`CD3` (cartage detail), `loop_PRF`/`PRF` (PO references + child `loop_N1` / `loop_CD3`), `loop_SPO`, `loop_EFI`/`BIN`
- **Domain Aggregate**: `ShipmentStatus` in `schemas/shipment_status.py`
  - Top-level: `shipment_id` (`B1002` or `CNI02`/`RFF`), `carrier_scac` (`B1003` or `NAD`), `reference_id` (`B1001` PRO/tracking), `parties: tuple[Party, ...]`, `references: tuple[Reference, ...]`, `marks_and_numbers: tuple[str, ...]` (`MAN`), `routing_legs: tuple[TransportRouteLeg, ...]` (`MS3`), `status_updates: tuple[StatusUpdateGroup, ...]` (`loop_LX` mapping `events[]` for `AT7`+`MS1`+`MS2`, `exceptions[]` for `Q7`, `lading`, `purchase_orders[]` for `loop_PRF`/`PRF`, `cartage_details[]` for `loop_CD3`/`CD3`)
- **Indexed `search_metadata`**:
  - `load_number`: `shipment_id`
  - `pro_number`: `reference_id`
  - `business_reference`: `shipment_id` or `reference_id`
  - `carrier_scac`: `carrier_scac`
  - `latest_status_code`: code of last status event in `status_updates`

---

### 6.3 X12 210 (& EDIFACT INVOIC/IFTMCS) — Freight Invoice (`freight_invoice`)

- **Bots Grammars**: Verified in [`210004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/210004010.py) and `3040/210003040.py`.
- **X12 210 Bots AST Structure**:
  - Header: `B3` (`B301` qualifier, `B302` invoice_number, `B303` shipment_id, `B304` payment_method, `B305` weight_unit, `B306` invoice_date, `B307` net_amount_due `N2`, `B309` delivery_date, `B311` carrier_scac, `B312` date_time_qualifier), `C2`, `C3` (currency), `ITD` (payment terms), `N9`, `G62`, `R3`, `H3`, `K1`
  - Parties & Equipment: `loop_N1`/`N1`, `loop_N7`/`N7` (`N7`, `M7`), `loop_SPO`, `loop_S5`/`S5`
  - Line Items `loop_LX`/`LX`:
    - `N9`, `POD` (Proof of Delivery name/date/time), `L5` (description/NMFC/commodity), `H1`/`H2` (hazmat), `L0` (billed weight, qty, volume), `L1` (freight rate, rate qualifier, charge `L104`, special charge code `L108`, description `L112`), `L4` (dimensions), `L7` (tariff), `K1`, `loop_N1`/`N1` (`loop_CD3`/`CD3`)
  - Totals: `L3` (`L301` weight, `L305` total charge `N2`, `L311` lading quantity)
- **Domain Aggregate**: `FreightInvoice` in `schemas/freight_invoice.py`
  - **Required**: `invoice_number` (`B302`), `net_amount_due: MoneyAmount` (`B307` + `C301`, mapped `1:1` from Bots AST decimal string), `carrier_scac` (`B311`)
  - **Fields**: `shipment_id` (`B303`), `payment_method` (`B304`), `invoice_date` (`B306`), `delivery_date` (`B309`), `currency` (`C301`), `payment_terms` (`ITD`), `parties`, `equipment`, `routing_legs` (`R3`), `stops` (`loop_S5`/`S5`), `line_items: tuple[FreightLineItem210, ...]` (`loop_LX`/`LX` combining `L5`, `L0`, `L1[]`, `POD`, `H1[]`, `L4[]`, `L7[]`), `totals: FreightInvoiceTotals` (`L3`)
- **Indexed `search_metadata`**:
  - `invoice_number`, `load_number` (`shipment_id`), `business_reference` (`invoice_number`), `carrier_scac`, `total_charge` (`net_amount_due.amount`), `currency`

---

### 6.4 X12 997 / X12 999 / EDIFACT CONTRL — Functional Acknowledgment (`functional_ack`)

- **Bots Grammars & Wire Handling**:
  - `X12 997`: Verified in [`997004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/997004010.py) (`AK1`, `loop_AK2`/`AK2` -> `loop_AK3`/`AK3` -> `AK4`, `AK5`, `AK9`)
  - `X12 999`: Verified in [`999005010.py`](../packages/edi/src/edi/core/grammar/x12/5010/999005010.py) (`AK1`, `loop_AK2`/`AK2` -> `loop_IK3`/`IK3` -> `CTX` & `loop_IK4`/`IK4` -> `CTX`, `IK5`, `AK9`)
  - `EDIFACT CONTRL`: [`functional_ack_parser.py`](../packages/edi/src/edi/domain/transaction/functional_ack_parser.py) & `core/bots/domain/parsers/edifact.py` currently process `UCI`/`UCM`/`UCS`/`UCD`. Add a minimal `CONTRL` Bots grammar (`UNH` -> `UCI` -> `loop_UCM` -> `loop_UCS` -> `UCD`, `UNT`) when enabling outbound `CONTRL` generation from Business JSON through `edi_json -> json_to_edi`.
- **Domain Aggregate**: `FunctionalAck` in `schemas/functional_ack.py`
  - **Fields**: `functional_group_id` (`AK101`), `group_control_number` (`AK102` or `UCI01`), `implementation_version` (`AK103` on `999`), `group_status` (`AK901` or `UCI04` via `ACK_STATUS_CODES`), `included_transaction_count` (`AK902`), `received_transaction_count` (`AK903`), `accepted_transaction_count` (`AK904`), `group_error_codes: tuple[str, ...]` (`AK905`–`AK909`), `transaction_responses: tuple[TransactionAckResponse, ...]` (`AK2` + `AK5`/`IK5` + `segment_errors[]` for `AK3`/`IK3` + `element_errors[]` for `AK4`/`IK4` + `contexts[]` for `CTX`)
  - **Registry Requirement**: Outbound `BUSINESS_JSON` with `document_type="functional_ack"` MUST supply `standard` and `transaction_type` (`"997"`, `"999"`, or `"CONTRL"`) so `CanonicalMapperRegistry` selects the right mapper without ambiguity.
- **Indexed `search_metadata`**:
  - `group_control_number`, `functional_group_id`, `business_reference` (`group_control_number`), `ack_status`, `accepted` (`bool`)

---

### 6.5 X12 856 & EDIFACT DESADV — Advance Ship Notice (`ship_notice`)

- **Bots Grammars**:
  - X12: [`856004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/856004010.py) (`ST` -> `BSN`, `DTM`, flat sibling array `loop_HL`/`HL` -> `LIN`/`SN1`/`PRF`/`PO4`/`PID`/`MEA`/`PKG`/`TD1`/`TD5`/`TD3`/`TD4`/`REF`/`MAN`/`loop_CLD`/`loop_N1`)
  - EDIFACT: [`DESADVD01BUN.py`](../packages/edi/src/edi/core/grammar/edifact/D01B/DESADVD01BUN.py) (`UNH` -> `BGM`, `DTM`, `loop_RFF`, `loop_NAD`, `loop_TDT`, `loop_EQD`, `loop_CPS` -> `loop_PAC` -> `loop_LIN`)
- **Domain Aggregate**: `ShipNotice` in `schemas/ship_notice.py`
  - **Flat `loop_HL` <-> Hierarchical Tree Reconstruction Rules**:
    - X12 `856` Bots AST stores `HL` entries as a **flat sibling sequence** (`loop_HL` or bare `HL`), linked strictly by `HL01` (node ID) and `HL02` (parent ID) with `HL03` level (`S` Shipment, `O` Order, `T` Tare, `P` Pack, `I` Item).
    - **Forward (`map_from_bots_ast`)**: Build an explicit parent-child index from `HL01`/`HL02`; reject cycles or missing parent `HL02` pointers cleanly with `CanonicalMappingError.invalid_schema(...)`. Expose a nested semantic tree (`shipment` -> `orders[]` -> `tares[]` / `packs[]` -> `items[]`, supporting common `S-O-T-P-I` and `S-O-P-I` trees) while capturing optional `hl_sequence` order when needed.
    - **Reverse (`to_bots_ast`)**: Depth-first traverse the semantic tree, assign contiguous sequential `HL01` IDs (`"1"`, `"2"`, ...) with valid parent `HL02` references, and emit a flat `loop_HL` sibling array into the Bots AST.
- **Indexed `search_metadata`**:
  - `asn_number` (`BSN02` / `BGM02`), `po_number` (first `PRF01`), `business_reference` (`asn_number`), `carrier_scac` (`TD503`), `ship_date` (`BSN03`/`DTM`)

---

### 6.6 Warehouse & Maritime Extensions (Phases 6–7)

Using the exact same `CanonicalDocumentMapper` protocol:
1. **`X12 940` (`warehouse_shipping_order`)**: Verified grammar [`940004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/940004010.py) — `W05` (order action, depositor order number `W0502`, PO `W0503`), `N1` warehouse/ship-to parties, `N9`, `G62`, `W66` carrier instructions, `loop_LX`/`LX` -> `loop_W01`/`W01` item lines (`W01`, `G69`, `N9`, `QTY`, `W20`). Metadata: `depositor_order_number`, `po_number`, `business_reference`.
2. **`X12 945` (`warehouse_shipping_advice`)**: Verified grammar [`945004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/945004010.py) — `W06` (reporting code, depositor order `W0602`, ship date `W0603`, shipment ID `W0604`), `N1`, `W27` carrier, `loop_LX`/`LX` (`MAN` SSCC-18, `PAL`, `loop_W12`/`W12` shipped vs ordered qty/lot/expiration). Metadata: `depositor_order_number`, `load_number`, `business_reference`.
3. **`X12 304` (`ocean_shipping_instruction`) & `X12 315` (`container_status`)**: Verified grammars [`304004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/304004010.py) & [`315004010.py`](../packages/edi/src/edi/core/grammar/x12/4010/315004010.py) — `B4`/`Q2`/`R4` port calls + vessel/container tracking, and `EDIFACT IFTMIN` for international forwarding instructions.

---

## 7. Dialect Resolution, Version Fallback & Application Integration

1. **Dialect Protocol per Transaction ([`x12_204.py`](../packages/edi/src/edi/domain/canonical/mappers/x12_204.py))**: Encapsulate structural differences across X12 `003040`, `004010`, and `005010` (e.g., `N9`/`K1` vs `L11`/`NTE`; `997` `AK3`/`AK4`/`AK5` vs `999` `IK3`/`IK4`/`IK5`/`CTX`) behind a `Protocol` selected from `standard_version`.
2. **Application Layer `standard_version` Fallback ([`compute_outbound_transform_use_case.py`](../packages/edi/src/edi/application/use_cases/pipeline/compute_outbound_transform_use_case.py))**:
   - Thread `standard_version: str | None = None` into `CanonicalDocumentMapper.to_bots_ast(...)` and `CanonicalMapperRegistry.to_bots_ast(...)`.
   - `ComputeOutboundTransformUseCase._prepare_asts_from_business_json()` passes `command.edi_headers.version` (from `OutboundRoute` / `EdiEnvelope`) so outbound `BUSINESS_JSON` payloads that omit `standard_version` automatically serialize in the partner's configured X12/EDIFACT dialect instead of defaulting to `004010`.
3. **Canonicalized Outbound Persistence ([`process_api_edi_json_use_case.py`](../packages/edi/src/edi/application/use_cases/process_api_edi_json_use_case.py))**:
   - `_persist_business_json_batch()` persists `payload=mapped.payload` (the validated canonical representation) rather than `raw_item`, ensuring inbound and outbound `business_json` rows store uniform normalized labels.
4. **Failure Isolation**:
   - Inbound (`RAW_EDI` → Workers): Bots AST (`edi_json`) succeeds independently; if a canonical mapper returns `CanonicalMappingError`, persist the `business_json` row with `status = FAILED` while keeping `edi_json` as `PARSED`.
   - Outbound (`POST /api/v1/edi_json`): Validate Business JSON synchronously via `CanonicalMapperRegistry.validate_business_json()`, returning HTTP `422` immediately with exact `field_path` on invalid input before saving any rows.

---

## 8. Cross-Layer Integration Specifications

### 8.1 Search Metadata Extraction Parity ([`metadata_extractor.py`](../packages/edi/src/edi/core/pipeline/metadata_extractor.py))

Add extractor rules to [`extractors.py`](../packages/edi/src/edi/domain/metadata/extractors.py) for `856`, `940`, `945`, `304`, `315`, `DESADV`, and `IFTSTA`, and align existing `204` extractors (`X12_204_MAPPING` and `LoadTender204.extract_search_metadata()`) to emit consistent indexed keys across both `edi_json` and `business_json`:
- `business_reference` (mandatory primary identifier on every transaction)
- `load_number` (`204`, `990`, `214`, `210`, `945`)
- `invoice_number` (`210`, `810`)
- `po_number` (`850`, `810`, `856`, `940`, `945`)
- `carrier_scac` (`204` — add `$..B2.B202` + `doc.carrier_scac` parity — alongside `990`, `214`, `210`, `856`, `940`, `945`)
- `group_control_number` (`997`, `999`, `CONTRL`)

### 8.2 Document Viewer Strategy Dispatch ([`interpretBusinessJson.ts`](../packages/ui/src/features/edi_document/interpretBusinessJson.ts))

Refactor `interpretBusinessJson.ts` cleanly as a `document_type`-keyed interpreter registry:

1. **Detection Fix (`isSingleBusinessJson`)**:
   ```ts
   function isSingleBusinessJson(value: unknown): value is JsonRecord {
     if (!isRecord(value)) return false;
     return (
       typeof value.document_type === 'string' &&
       value.document_type.trim().length > 0 &&
       typeof value.schema_version === 'string' &&
       value.schema_version.trim().length > 0
     );
   }
   ```
   Remove the `shipment_id` / `stops` check — `990`, `210`, `997`, `999`, `856`, `940`, and `945` documents do not carry `stops`.

2. **Strategy Registry (`Record<string, BusinessDocInterpreter>`)**:
   - `load_tender` → existing `LoadTender204` interpreter (Load Details, Totals, Stops, Handling Units, Commodities, Equipment)
   - `load_tender_response` → Tender Decision badge (`Accept` / `Decline`), Shipment ID, Carrier SCAC, Events (`V9`), References, Notes
   - `shipment_status` → Tracking / PRO & Shipment ID highlights, Carrier Routing (`MS3`), Status Milestone Timeline (`status_updates[]` with `AT7` events, geo coordinates, equipment, lading exceptions)
   - `freight_invoice` → Invoice #, Amount Due + Currency badge, Net Charge Totals, Terms, Line Items (`L5`/`L0`/`L1[]`/POD), Accessorial breakdown
   - `functional_ack` → Ack Decision badge (`Accepted` / `Rejected`), Functional Group & Control Number, Group counts, Transaction Responses & Segment/Element Errors table
   - `ship_notice` → ASN ID, Ship Date, Hierarchical Packaging Tree (Shipment → Orders → Packs/SSCC → Items & Quantities)
   - `warehouse_shipping_order` & `warehouse_shipping_advice` → Depositor Order #, Warehouse Parties, Item Pick/Ship Reconciliation lines
   - Fallback generic interpreter for unrecognized `document_type` rendering header scalar fields cleanly rather than assuming `LoadTender204`.

3. **Sample Generator Templates (`apps/edi/packages/ui`)**:
   Expose valid `BUSINESS_JSON` sample payloads in `EdiToolPage` / outbound composer for `204`, `990`, `214`, `210`, `997`, and `856`.

---

## 9. Incremental Delivery Plan & Verification Gates

Each phase ships as a self-contained vertical slice (Domain Schema + Bidirectional Mapper + `CanonicalMapperRegistry` registration + UI Interpreter + Full Test Suite):

| Phase | Deliverables | Key Verification Gate |
| :--- | :--- | :--- |
| **Phase 1** | Extract `EquipmentRef`, `MoneyAmount`, `MeasureQuantity`, `TransportRouteLeg`, `opt_loop_or_segment_list`, `parse_canonical_envelope` into `envelope.py`; replace `Equipment204` cleanly with `EquipmentRef` in `LoadTender204`; align `carrier_scac` in `X12_204_MAPPING` & `LoadTender204.extract_search_metadata()`; thread `standard_version` into `to_bots_ast(...)` & store `mapped.payload` in `ProcessApiEdiJsonUseCase`; ship `LoadTenderResponse990` + `x12_990.py`; refactor `interpretBusinessJson.ts` dispatch | Zero-mock schema validation, `990` round-trip (`3040` & `4010`), `standard_version` fallback tests, `load_tender_response` UI Vitest suite |
| **Phase 2** | Expand `EdiTransactionType`; ship `ShipmentStatus` + `x12_214.py` (`3040`/`4010`) + `edifact_iftsta.py`; add `shipment_status` timeline UI interpreter | `opt_loop_or_segment_list` tests (`AT7` with & without `MS1`/`MS2`), multi-standard registry resolution, milestone/POD/geo round-trips |
| **Phase 3** | Ship `FreightInvoice` + `x12_210.py` (`3040`/`4010`); exact `1:1` Bots AST decimal string validation on `MoneyAmount`; `freight_invoice` UI interpreter | Line-item + accessorial `L1` + `POD` + `L3` totals round-trips + `json_to_edi` / `edi_to_json` end-to-end `N2` money fidelity tests |
| **Phase 4** | Upgrade `CanonicalMapperRegistry._by_doc_key` to multi-entry list disambiguation; ship `FunctionalAck` + `x12_997.py` + `x12_999.py` + `edifact_contrl.py` (with minimal `CONTRL` Bots grammar); `functional_ack` UI error tree | Ambiguous `(functional_ack, x12)` fail-closed tests without `transaction_type`; round-trip accepted, accepted-with-errors, and rejected `AK3`/`AK4` + `IK3`/`IK4`/`CTX` |
| **Phase 5** | Ship `ShipNotice` + `x12_856.py` + `edifact_desadv.py`; flat `loop_HL` <-> nested tree reconstruction + cycle/orphan checks; `ship_notice` UI tree | Multi-level `S → O → T → P → I` flat `HL` sibling round-trip parity & `DESADV` cross-standard tests |
| **Phase 6** | Ship `WarehouseShippingOrder940`, `WarehouseShippingAdvice945`, plus `304`/`315`/`IFTMIN`; expand `EXTRACTOR_CONFIG` | End-to-end outbound `BUSINESS_JSON` → `edi_json` → `edi_messages` compute worker integration tests |

### Mandatory Quality Gates Per Phase

1. **Zero-Mock Domain & Schema Tests**: Invalid field types, missing required fields (`CanonicalMappingError` + `field_path`), `CodeLookup` bidirectional resolution, and `_FORBIDDEN_EDI_KEYS` assertions confirming zero EDI/extension key leakage.
2. **Bidirectional & Wire-Level Round-Trip Suite**: Both `bots_ast -> business_json -> bots_ast` and full Bots `raw_edi -> edi_to_json -> business_json -> to_bots_ast -> json_to_edi -> raw_edi` parity across `3040`, `4010`, `5010`, and EDIFACT samples (verifying `N2` money handling and flat `loop_HL` serialization).
3. **Database Integration Tests (Nested SAVEPOINTs)**: `BusinessJsonRepository` persistence, `doc_index` uniqueness, and `GIN` search query hits on `business_metadata`.
4. **Static Analysis & Boundaries**: `tach check`, `ruff check`, `ruff format --check`, `mypy --explicit-package-bases`, `semgrep` enterprise rules, `oxlint`, `tsc --noEmit`, and `vitest run`.
