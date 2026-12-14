"""Dynamic entry-point API module discovery for the Unified API Host Shell."""

from __future__ import annotations

import importlib.metadata
from collections.abc import Collection, Mapping
from typing import Protocol

import structlog
from seedwork.infra.api import LaunchableApiModule

logger = structlog.get_logger(__name__)

API_MODULES_ENTRY_POINT_GROUP = "soopa.api_modules"


class ApiModuleEntryPointPort(Protocol):
    """Minimal entry-point interface required for loading bounded-context API modules."""

    @property
    def name(self) -> str: ...

    @property
    def value(self) -> str: ...

    def load(self) -> type[object]: ...


def discover_api_module_entry_points() -> dict[str, ApiModuleEntryPointPort]:
    """Discovers installed ``soopa.api_modules`` entry points keyed by canonical app name."""
    discovered: dict[str, ApiModuleEntryPointPort] = {}
    for ep in importlib.metadata.entry_points(group=API_MODULES_ENTRY_POINT_GROUP):
        normalized = ep.name.strip().lower()
        if normalized:
            discovered[normalized] = ep
    return discovered


def get_api_module_instance(
    app_name: str,
    entry_points: Mapping[str, ApiModuleEntryPointPort] | None = None,
) -> LaunchableApiModule:
    """Loads and instantiates a discovered ``LaunchableApiModule`` plugin by canonical name."""
    catalog = entry_points if entry_points is not None else discover_api_module_entry_points()
    normalized = app_name.strip().lower()
    if normalized not in catalog:
        available = ", ".join(sorted(catalog)) or "<none>"
        raise ValueError(f"Unknown API module '{app_name}'. Installed plugins: {available}")

    ep = catalog[normalized]
    try:
        module_class = ep.load()
        instance = module_class()
    except Exception as exc:
        raise RuntimeError(
            f"Failed to load API module plugin '{normalized}' ({ep.value}): {exc}"
        ) from exc

    if not isinstance(instance, LaunchableApiModule):
        raise TypeError(
            f"Entry point '{ep.name}' ({ep.value}) does not satisfy LaunchableApiModule"
        )

    return instance


def parse_enabled_app_names(
    enabled_apps: str,
    available_apps: Collection[str] | None = None,
) -> tuple[str, ...]:
    """Parses ``ENABLED_APPS`` into deterministic module names validated against installed plugins."""
    available = (
        {name.strip().lower() for name in available_apps if name.strip()}
        if available_apps is not None
        else set(discover_api_module_entry_points())
    )
    tokens = [
        token.strip().lower()
        for token in enabled_apps.split(",")
        if token.strip() and token.strip().lower() != "platform"
    ]
    if not tokens:
        return ()

    wildcard = "*" in tokens or "all" in tokens
    requested = {token for token in tokens if token not in {"*", "all"}}
    unknown = requested - available
    if unknown:
        available_label = ", ".join(sorted(available)) or "<none>"
        raise ValueError(
            f"Unknown API module(s) in ENABLED_APPS: {', '.join(sorted(unknown))}. "
            f"Installed plugins: {available_label}"
        )
    if wildcard:
        return tuple(sorted(available))
    return tuple(sorted(requested))


def load_enabled_api_modules(
    enabled_apps: str,
    entry_points: Mapping[str, ApiModuleEntryPointPort] | None = None,
) -> list[LaunchableApiModule]:
    """Loads all enabled ``LaunchableApiModule`` plugins in deterministic order."""
    catalog = entry_points if entry_points is not None else discover_api_module_entry_points()
    app_names = parse_enabled_app_names(enabled_apps, available_apps=catalog.keys())
    modules = [get_api_module_instance(name, entry_points=catalog) for name in app_names]
    logger.info("unified_api_modules_loaded", enabled_apps=list(app_names))
    return modules


__all__ = [
    "API_MODULES_ENTRY_POINT_GROUP",
    "ApiModuleEntryPointPort",
    "discover_api_module_entry_points",
    "get_api_module_instance",
    "load_enabled_api_modules",
    "parse_enabled_app_names",
]
