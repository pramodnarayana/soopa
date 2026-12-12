"""Declarative REPLICATION_GRAPH and Kahn topological sort for IP Control Plane -> Data Plane sync."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from ip.engine.domain.enums import IpConfigEntityType


@dataclass(frozen=True)
class ConfigReplicationNode:
    """Declarative entity replication descriptor inside IP_REPLICATION_GRAPH."""

    entity_type: IpConfigEntityType
    depends_on: tuple[IpConfigEntityType, ...] = ()
    include_shared: bool = False


IP_REPLICATION_GRAPH: tuple[ConfigReplicationNode, ...] = (
    # Layer 0: Independent root config entities
    ConfigReplicationNode(
        entity_type=IpConfigEntityType.CONNECTION,
        depends_on=(),
        include_shared=False,
    ),
    # Layer 1: FK-dependent config entities (depend on CONNECTION)
    ConfigReplicationNode(
        entity_type=IpConfigEntityType.CONNECTION_ENTITY,
        depends_on=(IpConfigEntityType.CONNECTION,),
        include_shared=False,
    ),
    ConfigReplicationNode(
        entity_type=IpConfigEntityType.CONNECTION_POLICY,
        depends_on=(IpConfigEntityType.CONNECTION,),
        include_shared=False,
    ),
    ConfigReplicationNode(
        entity_type=IpConfigEntityType.MAPPING_SPEC,
        depends_on=(IpConfigEntityType.CONNECTION,),
        include_shared=False,
    ),
    # Layer 2: Stitches depend on CONNECTION, CONNECTION_ENTITY, and MAPPING_SPEC
    ConfigReplicationNode(
        entity_type=IpConfigEntityType.STITCH,
        depends_on=(
            IpConfigEntityType.CONNECTION,
            IpConfigEntityType.CONNECTION_ENTITY,
            IpConfigEntityType.MAPPING_SPEC,
        ),
        include_shared=False,
    ),
)


def topological_replication_order(
    graph: tuple[ConfigReplicationNode, ...] = IP_REPLICATION_GRAPH,
) -> tuple[ConfigReplicationNode, ...]:
    """Sort replication nodes in deterministic Kahn topological order (Layer 0 -> Layer N)."""
    by_type = {node.entity_type: node for node in graph}
    in_degree: dict[IpConfigEntityType, int] = {
        node.entity_type: len(node.depends_on) for node in graph
    }
    dependents: dict[IpConfigEntityType, list[IpConfigEntityType]] = {
        node.entity_type: [] for node in graph
    }
    for node in graph:
        for dep in node.depends_on:
            if dep not in by_type:
                raise ValueError(
                    f"REPLICATION_GRAPH entity '{node.entity_type.value}' depends on unknown '{dep.value}'."
                )
            dependents[dep].append(node.entity_type)

    queue: deque[IpConfigEntityType] = deque(
        node.entity_type for node in graph if in_degree[node.entity_type] == 0
    )
    ordered: list[ConfigReplicationNode] = []

    while queue:
        current = queue.popleft()
        ordered.append(by_type[current])
        for child in dependents[current]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                queue.append(child)

    if len(ordered) != len(graph):
        raise ValueError("Cycle detected in IP_REPLICATION_GRAPH.")
    return tuple(ordered)


__all__ = [
    "IP_REPLICATION_GRAPH",
    "ConfigReplicationNode",
    "topological_replication_order",
]
