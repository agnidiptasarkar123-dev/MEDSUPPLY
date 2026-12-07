import heapq
from collections import deque
from dataclasses import dataclass

from app.engine.network_intelligence.constants import (
    MAX_ALTERNATIVE_PATHS,
    MAX_DEPENDENCY_PATH_LENGTH,
    EdgeType,
    NodeType,
)
from app.engine.network_intelligence.domain import (
    DependencyNodeRef,
    DependencyPathStep,
    NetworkAnalysisSnapshot,
)
from app.engine.redistribution.domain import TransitLink


@dataclass(frozen=True, slots=True)
class ShortestTransitPath:
    """Deterministic minimum-transit-day directed path result."""

    source_facility_id: str
    target_facility_id: str
    total_transit_days: int
    bottleneck_capacity_units: int
    links: tuple[TransitLink, ...]


@dataclass(frozen=True, slots=True)
class LinkRemovalImpact:
    """Exact graph impact of removing one directed TransitLink from a copied adjacency view."""

    link: TransitLink
    baseline_reachable_pairs: int
    remaining_reachable_pairs: int
    lost_facility_pairs: tuple[tuple[str, str], ...]
    direct_pair_alternatives_remaining: int
    isolates_target_completely: bool


@dataclass(frozen=True, slots=True)
class RegionalDependencyGraph:
    """Immutable deterministic multi-entity graph & strictly directed facility transit view."""

    facility_ids: tuple[str, ...]
    medicine_ids: tuple[str, ...]
    supplier_ids: tuple[str, ...]
    links_by_id: dict[str, TransitLink]
    adj: dict[str, tuple[TransitLink, ...]]
    nodes: tuple[DependencyNodeRef, ...]
    edges: tuple[DependencyPathStep, ...]


def build_regional_dependency_graph(
    *,
    snapshot: NetworkAnalysisSnapshot,
) -> RegionalDependencyGraph:
    """Build stable sorted multi-entity dependency graph respecting exact directed edges."""
    fac_ids = tuple(sorted(f.facility_id for f in snapshot.facilities))
    med_ids = tuple(sorted(m.medicine_id for m in snapshot.medicines))
    sup_ids = tuple(sorted(s.supplier_id for s in snapshot.suppliers))
    links_by_id = {t.link_id: t for t in snapshot.transit_links}

    adj_lists: dict[str, list[TransitLink]] = {fid: [] for fid in fac_ids}
    for link in sorted(
        snapshot.transit_links,
        key=lambda t: (t.from_facility_id, t.to_facility_id, t.transit_days, t.link_id),
    ):
        adj_lists[link.from_facility_id].append(link)

    nodes: list[DependencyNodeRef] = []
    for f in sorted(snapshot.facilities, key=lambda x: x.facility_id):
        nodes.append(
            DependencyNodeRef(
                node_id=f"FAC:{f.facility_id}",
                node_type=NodeType.FACILITY,
                label=f.facility_name,
            )
        )
    for m in sorted(snapshot.medicines, key=lambda x: x.medicine_id):
        nodes.append(
            DependencyNodeRef(
                node_id=f"MED:{m.medicine_id}",
                node_type=NodeType.MEDICINE,
                label=m.medicine_name,
            )
        )
    for s in sorted(snapshot.suppliers, key=lambda x: x.supplier_id):
        nodes.append(
            DependencyNodeRef(
                node_id=f"SUP:{s.supplier_id}",
                node_type=NodeType.SUPPLIER,
                label=s.supplier_name,
            )
        )
    for t in sorted(snapshot.transit_links, key=lambda x: x.link_id):
        nodes.append(
            DependencyNodeRef(
                node_id=f"LNK:{t.link_id}",
                node_type=NodeType.TRANSIT_LINK,
                label=f"{t.from_facility_id}->{t.to_facility_id}",
            )
        )

    edges: list[DependencyPathStep] = []
    seen_fm: set[tuple[str, str]] = set()
    for fc in sorted(snapshot.forecasts, key=lambda x: (x.facility_id, x.medicine_id)):
        seen_fm.add((fc.facility_id, fc.medicine_id))
        edges.append(
            DependencyPathStep(
                edge_id=f"FM:{fc.facility_id}:{fc.medicine_id}",
                edge_type=EdgeType.FACILITY_HANDLES_MEDICINE,
                source_node_id=f"FAC:{fc.facility_id}",
                target_node_id=f"MED:{fc.medicine_id}",
                weight=float(fc.usable_stock),
                capacity_units=None,
                provenance_ref=f"forecast:{fc.facility_id}:{fc.medicine_id}",
            )
        )
    for b in sorted(snapshot.batches, key=lambda x: (x.facility_id, x.medicine_id, x.batch_id)):
        fm = (b.facility_id, b.medicine_id)
        if fm not in seen_fm:
            seen_fm.add(fm)
            edges.append(
                DependencyPathStep(
                    edge_id=f"FM:{b.facility_id}:{b.medicine_id}",
                    edge_type=EdgeType.FACILITY_HANDLES_MEDICINE,
                    source_node_id=f"FAC:{b.facility_id}",
                    target_node_id=f"MED:{b.medicine_id}",
                    weight=float(b.quantity),
                    capacity_units=None,
                    provenance_ref=f"batch:{b.batch_id}",
                )
            )

    for s in sorted(snapshot.suppliers, key=lambda x: (x.supplier_id, x.medicine_id)):
        edges.append(
            DependencyPathStep(
                edge_id=f"SM:{s.supplier_id}:{s.medicine_id}",
                edge_type=EdgeType.SUPPLIES_MEDICINE,
                source_node_id=f"SUP:{s.supplier_id}",
                target_node_id=f"MED:{s.medicine_id}",
                weight=float(s.lead_time_days),
                capacity_units=s.maximum_order_quantity,
                provenance_ref=f"supplier:{s.supplier_id}",
            )
        )

    for t in sorted(snapshot.transit_links, key=lambda x: x.link_id):
        edges.append(
            DependencyPathStep(
                edge_id=f"TR:{t.link_id}",
                edge_type=EdgeType.DIRECTED_TRANSIT,
                source_node_id=f"FAC:{t.from_facility_id}",
                target_node_id=f"FAC:{t.to_facility_id}",
                weight=float(t.transit_days),
                capacity_units=t.max_units,
                provenance_ref=f"transit_link:{t.link_id}",
            )
        )

    return RegionalDependencyGraph(
        facility_ids=fac_ids,
        medicine_ids=med_ids,
        supplier_ids=sup_ids,
        links_by_id=links_by_id,
        adj={k: tuple(v) for k, v in adj_lists.items()},
        nodes=tuple(nodes),
        edges=tuple(edges),
    )


def copy_graph_without_links(
    graph: RegionalDependencyGraph,
    excluded_link_ids: frozenset[str],
) -> dict[str, tuple[TransitLink, ...]]:
    """Return a copied directed adjacency view with specified link IDs removed."""
    return {
        fac_id: tuple(link for link in links if link.link_id not in excluded_link_ids)
        for fac_id, links in graph.adj.items()
    }


def compute_directed_reachability(
    graph: RegionalDependencyGraph,
    source_facility_id: str,
    *,
    excluded_link_ids: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Return deterministically sorted facility IDs strictly reachable via directed links."""
    if source_facility_id not in graph.adj:
        return ()
    adj = copy_graph_without_links(graph, excluded_link_ids) if excluded_link_ids else graph.adj
    visited: set[str] = set()
    queue: deque[str] = deque([source_facility_id])
    while queue:
        curr = queue.popleft()
        for link in adj.get(curr, ()):
            nxt = link.to_facility_id
            if nxt != source_facility_id and nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return tuple(sorted(visited))


def compute_all_reachable_pairs(
    graph: RegionalDependencyGraph,
    *,
    excluded_link_ids: frozenset[str] = frozenset(),
) -> tuple[tuple[str, str], ...]:
    """Enumerate all reachable distinct ``(source_fac, target_fac)`` directed pairs."""
    pairs: list[tuple[str, str]] = []
    for src in graph.facility_ids:
        for dst in compute_directed_reachability(graph, src, excluded_link_ids=excluded_link_ids):
            pairs.append((src, dst))
    return tuple(pairs)


def shortest_transit_path_dijkstra(
    graph: RegionalDependencyGraph,
    source_facility_id: str,
    target_facility_id: str,
    *,
    excluded_link_ids: frozenset[str] = frozenset(),
) -> ShortestTransitPath | None:
    """Compute minimum ``transit_days`` directed path deterministically via Dijkstra."""
    if (
        source_facility_id not in graph.adj
        or target_facility_id not in graph.adj
        or source_facility_id == target_facility_id
    ):
        return None
    adj = copy_graph_without_links(graph, excluded_link_ids) if excluded_link_ids else graph.adj
    best_cost: dict[str, tuple[int, tuple[str, ...]]] = {source_facility_id: (0, ())}
    heap: list[tuple[int, tuple[str, ...], str, tuple[TransitLink, ...]]] = [
        (0, (), source_facility_id, ())
    ]

    while heap:
        cost, key_seq, node, path = heapq.heappop(heap)
        recorded = best_cost.get(node)
        if recorded is not None and (cost, key_seq) > recorded:
            continue
        if node == target_facility_id:
            min_cap = min(edge.max_units for edge in path)
            return ShortestTransitPath(
                source_facility_id=source_facility_id,
                target_facility_id=target_facility_id,
                total_transit_days=cost,
                bottleneck_capacity_units=min_cap,
                links=path,
            )
        for link in adj.get(node, ()):
            nxt = link.to_facility_id
            nxt_cost = cost + link.transit_days
            nxt_seq = (*key_seq, link.link_id)
            prev = best_cost.get(nxt)
            if prev is None or (nxt_cost, nxt_seq) < prev:
                best_cost[nxt] = (nxt_cost, nxt_seq)
                heapq.heappush(heap, (nxt_cost, nxt_seq, nxt, (*path, link)))
    return None


def find_alternative_directed_paths(
    graph: RegionalDependencyGraph,
    source_facility_id: str,
    target_facility_id: str,
    *,
    excluded_link_ids: frozenset[str] = frozenset(),
    max_paths: int = MAX_ALTERNATIVE_PATHS,
    max_hops: int = MAX_DEPENDENCY_PATH_LENGTH,
) -> tuple[tuple[TransitLink, ...], ...]:
    """Enumerate up to ``max_paths`` simple directed paths under bounded hop search."""
    if (
        source_facility_id not in graph.adj
        or target_facility_id not in graph.adj
        or source_facility_id == target_facility_id
    ):
        return ()
    adj = copy_graph_without_links(graph, excluded_link_ids) if excluded_link_ids else graph.adj
    results: list[tuple[TransitLink, ...]] = []
    stack: list[tuple[str, tuple[TransitLink, ...], frozenset[str]]] = [
        (source_facility_id, (), frozenset({source_facility_id}))
    ]
    while stack and len(results) < max_paths:
        node, path, visited = stack.pop()
        if len(path) >= max_hops:
            continue
        # Iterate reversed so LIFO DFS visits sorted edges deterministically
        for link in reversed(adj.get(node, ())):
            nxt = link.to_facility_id
            if nxt in visited:
                continue
            new_path = (*path, link)
            if nxt == target_facility_id:
                results.append(new_path)
                if len(results) >= max_paths:
                    break
            else:
                stack.append((nxt, new_path, visited | {nxt}))
    results.sort(
        key=lambda p: (sum(x.transit_days for x in p), len(p), tuple(x.link_id for x in p))
    )
    return tuple(results[:max_paths])


def analyze_link_removal_impact(
    graph: RegionalDependencyGraph,
    link_id: str,
    *,
    baseline_pairs: frozenset[tuple[str, str]] | None = None,
) -> LinkRemovalImpact:
    """Measure exact connectivity loss in a copied graph without ``link_id``."""
    link = graph.links_by_id[link_id]
    base = (
        baseline_pairs
        if baseline_pairs is not None
        else frozenset(compute_all_reachable_pairs(graph))
    )
    excluded = frozenset({link_id})
    after = frozenset(compute_all_reachable_pairs(graph, excluded_link_ids=excluded))
    lost = tuple(sorted(base - after))
    alts = find_alternative_directed_paths(
        graph,
        link.from_facility_id,
        link.to_facility_id,
        excluded_link_ids=excluded,
    )
    target_inbound_remaining = any(dst == link.to_facility_id for _, dst in after)
    return LinkRemovalImpact(
        link=link,
        baseline_reachable_pairs=len(base),
        remaining_reachable_pairs=len(after),
        lost_facility_pairs=lost,
        direct_pair_alternatives_remaining=len(alts),
        isolates_target_completely=not target_inbound_remaining,
    )


def compute_fragmentation_components(graph: RegionalDependencyGraph) -> int:
    """Count undirected connected components purely as a structural fragmentation summary."""
    if not graph.facility_ids:
        return 0
    undirected: dict[str, set[str]] = {fid: set() for fid in graph.facility_ids}
    for link in graph.links_by_id.values():
        undirected[link.from_facility_id].add(link.to_facility_id)
        undirected[link.to_facility_id].add(link.from_facility_id)
    visited: set[str] = set()
    components = 0
    for fid in graph.facility_ids:
        if fid in visited:
            continue
        components += 1
        q: deque[str] = deque([fid])
        visited.add(fid)
        while q:
            curr = q.popleft()
            for nbr in sorted(undirected[curr]):
                if nbr not in visited:
                    visited.add(nbr)
                    q.append(nbr)
    return components


def compute_strongly_connected_components(graph: RegionalDependencyGraph) -> int:
    """Count directed strongly connected components (Tarjan) across facility nodes."""
    if not graph.facility_ids:
        return 0
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    scc_count = 0

    def strongconnect(node: str) -> None:
        nonlocal index_counter, scc_count
        indices[node] = index_counter
        lowlink[node] = index_counter
        index_counter += 1
        stack.append(node)
        on_stack.add(node)

        for link in graph.adj.get(node, ()):
            nbr = link.to_facility_id
            if nbr not in indices:
                strongconnect(nbr)
                lowlink[node] = min(lowlink[node], lowlink[nbr])
            elif nbr in on_stack:
                lowlink[node] = min(lowlink[node], indices[nbr])

        if lowlink[node] == indices[node]:
            scc_count += 1
            while True:
                w = stack.pop()
                on_stack.remove(w)
                if w == node:
                    break

    for fid in graph.facility_ids:
        if fid not in indices:
            strongconnect(fid)
    return scc_count
