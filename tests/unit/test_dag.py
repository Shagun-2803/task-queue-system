"""Unit tests for app/dag/graph.py: Kahn's algorithm, cycle detection, descendants.

Graphs are dicts {node: [nodes it depends on]} (edges point to parents).
"""
import random

import pytest

from app.dag.graph import CycleError, UnknownDependency, descendants, find_cycle, topological_order


def assert_valid_order(deps, order):
    """Every node appears once, and every parent comes before its child."""
    assert sorted(order, key=str) == sorted(deps, key=str)
    position = {node: i for i, node in enumerate(order)}
    for node, parents in deps.items():
        for parent in parents:
            assert position[parent] < position[node], (parent, node)


def assert_is_cycle(deps, cycle):
    """cycle = [n0, n1, ..., n0] where each node depends on the next."""
    assert len(cycle) >= 2
    assert cycle[0] == cycle[-1]
    for node, parent in zip(cycle, cycle[1:]):
        assert parent in deps[node], (node, parent)


# --- topological order ------------------------------------------------------------

def test_empty_graph():
    assert topological_order({}) == []


def test_single_node():
    assert topological_order({"a": []}) == ["a"]


def test_chain():
    deps = {"c": ["b"], "b": ["a"], "a": []}
    assert topological_order(deps) == ["a", "b", "c"]


def test_diamond():
    #     a
    #    / \
    #   b   c
    #    \ /
    #     d
    deps = {"a": [], "b": ["a"], "c": ["a"], "d": ["b", "c"]}
    assert topological_order(deps) == ["a", "b", "c", "d"]


def test_ties_are_broken_by_input_order():
    assert topological_order({"z": [], "y": [], "x": []}) == ["z", "y", "x"]
    deps = {"root": [], "second": ["root"], "first": ["root"]}
    assert topological_order(deps) == ["root", "second", "first"]


def test_disconnected_components():
    deps = {"a": [], "b": ["a"], "x": [], "y": ["x"]}
    assert_valid_order(deps, topological_order(deps))


def test_duplicate_dependency_entries_are_harmless():
    deps = {"a": [], "b": ["a", "a"]}
    assert topological_order(deps) == ["a", "b"]


def test_integer_nodes():
    deps = {3: [1, 2], 1: [], 2: [1]}
    assert topological_order(deps) == [1, 2, 3]


def test_unknown_dependency_is_reported():
    with pytest.raises(UnknownDependency) as excinfo:
        topological_order({"a": ["ghost"]})
    assert "ghost" in str(excinfo.value)
    assert excinfo.value.node == "a"
    assert excinfo.value.missing == "ghost"


# --- cycles -----------------------------------------------------------------------

def test_self_dependency_is_a_cycle():
    with pytest.raises(CycleError) as excinfo:
        topological_order({"a": ["a"]})
    assert excinfo.value.cycle == ["a", "a"]


def test_two_node_cycle():
    deps = {"a": ["b"], "b": ["a"]}
    with pytest.raises(CycleError) as excinfo:
        topological_order(deps)
    assert_is_cycle(deps, excinfo.value.cycle)
    assert len(excinfo.value.cycle) == 3


def test_cycle_inside_a_larger_graph_reports_only_the_cycle():
    # root -> a -> b -> c -> a (cycle a,b,c); d depends on the cycle; e is fine
    deps = {"root": [], "a": ["root", "c"], "b": ["a"], "c": ["b"], "d": ["c"], "e": ["root"]}
    with pytest.raises(CycleError) as excinfo:
        topological_order(deps)
    cycle = excinfo.value.cycle
    assert_is_cycle(deps, cycle)
    assert set(cycle) == {"a", "b", "c"}


def test_cycle_message_shows_the_path():
    with pytest.raises(CycleError) as excinfo:
        topological_order({"a": ["b"], "b": ["a"]})
    assert " -> " in str(excinfo.value)


def test_find_cycle_returns_none_for_a_dag():
    assert find_cycle({"a": [], "b": ["a"]}) is None


def test_find_cycle_returns_the_cycle():
    deps = {"a": ["b"], "b": ["c"], "c": ["a"]}
    assert_is_cycle(deps, find_cycle(deps))


# --- properties on random graphs -------------------------------------------------

def _random_dag(rng, n):
    """Edges only point to nodes earlier in a hidden order, so there is no cycle;
    then the dict is shuffled so the input order says nothing."""
    hidden = list(range(n))
    rng.shuffle(hidden)
    deps = {}
    for i, node in enumerate(hidden):
        k = rng.randint(0, min(i, 4))
        deps[node] = rng.sample(hidden[:i], k)
    items = list(deps.items())
    rng.shuffle(items)
    return dict(items)


def test_property_random_dags_get_a_valid_order():
    rng = random.Random(4)
    for _ in range(300):
        deps = _random_dag(rng, rng.randint(0, 40))
        assert_valid_order(deps, topological_order(deps))


def test_property_adding_a_back_edge_creates_a_reported_cycle():
    rng = random.Random(6)
    for _ in range(300):
        deps = _random_dag(rng, rng.randint(2, 40))
        order = topological_order(deps)
        # make an earlier node depend on a later one that (transitively) depends on it
        child = rng.choice(order[1:])
        ancestor = _some_ancestor(deps, child, rng)
        if ancestor is None:
            continue
        deps[ancestor] = list(deps[ancestor]) + [child]
        with pytest.raises(CycleError) as excinfo:
            topological_order(deps)
        assert_is_cycle(deps, excinfo.value.cycle)


def _some_ancestor(deps, node, rng):
    seen, stack = set(), list(deps[node])
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(deps[current])
    return rng.choice(sorted(seen)) if seen else None


def test_property_order_is_deterministic():
    rng = random.Random(10)
    deps = _random_dag(rng, 30)
    assert topological_order(deps) == topological_order(dict(deps))


# --- descendants ------------------------------------------------------------------

CHILDREN = {"a": {"b", "c"}, "b": {"d"}, "c": {"d"}, "d": set(), "x": {"y"}, "y": set()}


def _children_of(nodes):
    return set().union(*(CHILDREN[n] for n in nodes)) if nodes else set()


def test_descendants_of_a_diamond_root():
    assert descendants({"a"}, _children_of) == {"b", "c", "d"}


def test_descendants_exclude_the_roots_and_unrelated_nodes():
    assert descendants({"b"}, _children_of) == {"d"}
    assert descendants({"d"}, _children_of) == set()


def test_descendants_query_one_level_at_a_time():
    """children_of is called once per level (one database query per level)."""
    calls = []

    def recording(nodes):
        calls.append(set(nodes))
        return _children_of(nodes)

    descendants({"a"}, recording)
    assert calls == [{"a"}, {"b", "c"}, {"d"}]


def test_descendants_terminate_on_a_cycle():
    cyclic = {"a": {"b"}, "b": {"a"}}
    assert descendants({"a"}, lambda ns: set().union(*(cyclic[n] for n in ns))) == {"b"}
