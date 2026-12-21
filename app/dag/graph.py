"""Directed acyclic graphs: topological order (Kahn's algorithm), cycle
detection, and descendants. Written from scratch; pure functions.

A graph is a mapping  node -> iterable of nodes it depends on  (its
parents). "a depends on b" means b must finish before a may start.

Kahn's algorithm (1962):
    1. in_degree[n] = number of (distinct) parents of n
    2. every node with in_degree 0 is "ready"
    3. repeatedly take a ready node, append it to the order, and decrement
       the in_degree of each of its children; children reaching 0 become ready
    4. if some nodes were never taken, they are on a cycle or depend on one
Each node and each edge is handled once: O(V + E).

Ready nodes are kept in the MinHeap from app/scheduling, keyed by their
position in the input, so the result is deterministic (ties keep input
order) and the same input always gives the same order.
"""
from typing import Callable, Hashable, Iterable, Mapping, Optional, TypeVar

from app.scheduling.heap import MinHeap

N = TypeVar("N", bound=Hashable)


class UnknownDependency(ValueError):
    def __init__(self, node, missing):
        super().__init__(f"{node!r} depends on {missing!r}, which does not exist")
        self.node = node
        self.missing = missing


class CycleError(ValueError):
    """The graph has a cycle. `cycle` is [n0, n1, ..., n0]: each depends on the next."""

    def __init__(self, cycle: list):
        path = " -> ".join(repr(n) for n in cycle)
        super().__init__(f"dependency cycle: {path} (each depends on the next)")
        self.cycle = cycle


def topological_order(deps: Mapping[N, Iterable[N]]) -> list[N]:
    """All nodes, parents before children. Raises UnknownDependency or CycleError."""
    position = {node: i for i, node in enumerate(deps)}
    parents_of: dict = {}
    for node, parents in deps.items():
        unique = []
        for parent in parents:
            if parent not in position:
                raise UnknownDependency(node, parent)
            if parent not in unique:  # a listed-twice edge counts once
                unique.append(parent)
        parents_of[node] = unique

    children_of: dict = {node: [] for node in deps}
    in_degree = {}
    for node, parents in parents_of.items():
        in_degree[node] = len(parents)
        for parent in parents:
            children_of[parent].append(node)

    # (position, node): positions are unique, so nodes are never compared.
    ready = MinHeap((position[n], n) for n in deps if in_degree[n] == 0)
    order = []
    while ready:
        _, node = ready.pop()
        order.append(node)
        for child in children_of[node]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                ready.push((position[child], child))

    if len(order) < len(deps):
        stuck = [n for n in deps if in_degree[n] > 0]  # in input order
        raise CycleError(_extract_cycle(stuck, parents_of, in_degree))
    return order


def _extract_cycle(stuck: list, parents_of: dict, in_degree: dict) -> list:
    """Find one actual cycle among the nodes Kahn's algorithm could not order.

    Every stuck node still has at least one stuck parent (that is why its
    in_degree never reached 0). So walking "to a stuck parent" from any stuck
    node can go on forever; with finitely many nodes it must revisit one,
    and the walk from that node's first visit is a cycle.
    """
    path: list = []
    first_seen: dict = {}
    node = stuck[0]
    while node not in first_seen:
        first_seen[node] = len(path)
        path.append(node)
        node = next(p for p in parents_of[node] if in_degree[p] > 0)
    return path[first_seen[node]:] + [node]


def find_cycle(deps: Mapping[N, Iterable[N]]) -> Optional[list[N]]:
    """A cycle as [n0, ..., n0], or None if the graph is acyclic."""
    try:
        topological_order(deps)
    except CycleError as error:
        return error.cycle
    return None


def descendants(roots: Iterable[N], children_of: Callable[[set], set]) -> set:
    """Everything reachable from `roots` (excluding the roots), breadth first.

    `children_of(nodes)` returns the children of a whole set of nodes, so a
    database-backed caller needs one query per level, not one per node. The
    `seen` set makes this terminate even if the data contains a cycle.
    """
    seen = set(roots)
    frontier = set(roots)
    found: set = set()
    while frontier:
        children = set(children_of(frontier)) - seen
        found |= children
        seen |= children
        frontier = children
    return found
