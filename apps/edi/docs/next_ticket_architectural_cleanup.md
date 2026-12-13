# Architectural Follow-Up Notes (Next Ticket)

Recorded from Business JSON implementation review on `2026-12-13`.

## 1. Make `core/platform/apps/unified-api` 100% App-Agnostic
- **Current Gap**:
  - EDI HTTP routers, Pydantic wire DTOs, error mappers, and FastAPI dependency wiring still live inside `core/platform/apps/unified-api/src/unified_api/adapters/inbound/http/edi/` and `dependencies/edi/`.
  - `apps/edi/packages/edi/src/edi/module.py` reaches back into `unified_api` to mount those routers.
  - `core/platform/apps/unified-api/src/unified_api/registry.py` hardcodes `API_MODULE_REGISTRY = {"ip": ..., "edi": ...}`, and `main.py` sets `shell.state.edi_app = None`.
- **Target GOLD Standard**:
  - Move all EDI HTTP routers, Pydantic DTOs, error mappers, and DI wiring into `apps/edi/packages/edi/src/edi/adapters/inbound/http/` (matching how `apps/ip` owns `ip/engine/adapters/inbound/api/`).
  - Keep `unified-api` strictly responsible for host concerns (`ucp`, `identity`, `notifications`, auth/tenant middleware, generic HTTP headers/guards, `LaunchableApiModule`).
  - Replace the hardcoded `API_MODULE_REGISTRY` dict with package entry-point / plugin discovery (`importlib.metadata.entry_points(group="soopa.api_modules")`).

## 2. Consolidate `EdiTraceEventType` Replay Audit Events
- **Current Gap**:
  - Pipeline orchestration (`PipelineEventType`) correctly has **zero** replay events — replay dispatches normal `TRANSFORMATION_REQUESTED` / `DELIVERY_REQUESTED` events.
  - However, `EdiTraceEventType` (`apps/edi/packages/edi/src/edi/domain/enums.py`) currently carries 7 overlapping/inconsistent replay-related members:
    - `REPLAY_TRIGGERED` (single replay on child)
    - `REPLAY_TRANSFORM` & `REPLAY_DELIVER` (bulk replay only)
    - `MODIFY_AND_REPLAY_TRANSFORM` & `MODIFY_AND_REPLAY_DELIVER` (parent trace on edit)
    - `CREATED_FROM_MODIFICATION` (child trace on edit)
    - `MODIFIED_AND_REPLAYED` (unused dead enum member; also mapped in frontend `TRACE_EVENT_LABELS`)
- **Target GOLD Standard**:
  - Keep **zero** replay events in `PipelineEventType`.
  - Collapse those 7 `EdiTraceEventType` members into a single parent-side audit event `REPLAY_REQUESTED` carrying structured metadata (`checkpoint`, `mode: STANDARD | BULK | MODIFIED`, `new_trace_id`, `actor`), with child traces recording normal lifecycle events and explicit structured replay-trigger metadata/columns.
