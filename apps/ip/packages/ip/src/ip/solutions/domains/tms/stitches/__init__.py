"""TMS domain L4 Hub-and-Spoke handlers and stitch instances."""

from __future__ import annotations

from ip.engine.domain.stitch.stitch import Stitch
from ip.solutions.domains.tms.stitches.load_tender_erp_sync import (
    TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
    build_load_tender_erp_sync_stitch,
    register_tms_handlers,
    sync_load_tender_to_erp,
)


def build_tms_stitches() -> tuple[Stitch, ...]:
    """Return all built-in Stitch instances owned by the TMS bounded context."""
    return (build_load_tender_erp_sync_stitch(),)


__all__ = [
    "TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID",
    "build_load_tender_erp_sync_stitch",
    "build_tms_stitches",
    "register_tms_handlers",
    "sync_load_tender_to_erp",
]
