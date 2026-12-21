"""Unit tests for the binary min-heap in app/scheduling/heap.py."""
import heapq
import random

import pytest

from app.scheduling.heap import MinHeap


def test_empty_heap():
    heap = MinHeap()
    assert len(heap) == 0
    assert not heap
    with pytest.raises(IndexError):
        heap.pop()
    with pytest.raises(IndexError):
        heap.peek()


def test_pop_returns_smallest_first():
    heap = MinHeap()
    for value in [5, 3, 8, 1, 9, 2]:
        heap.push(value)

    assert heap.peek() == 1
    assert [heap.pop() for _ in range(6)] == [1, 2, 3, 5, 8, 9]
    assert not heap


def test_duplicates_are_kept():
    heap = MinHeap()
    for value in [2, 1, 2, 1]:
        heap.push(value)
    assert [heap.pop() for _ in range(4)] == [1, 1, 2, 2]


def test_tuples_order_by_first_then_second_element():
    heap = MinHeap()
    for item in [(2, "b"), (1, "z"), (2, "a"), (1, "a")]:
        heap.push(item)
    assert [heap.pop() for _ in range(4)] == [(1, "a"), (1, "z"), (2, "a"), (2, "b")]


def test_heapify_builds_a_valid_heap_from_a_list():
    values = [9, 4, 7, 1, 8, 2, 6, 3, 5]
    heap = MinHeap(values)

    assert heap.is_valid()
    assert len(heap) == 9
    assert [heap.pop() for _ in range(9)] == sorted(values)


def test_heapify_does_not_modify_the_callers_list():
    values = [3, 1, 2]
    MinHeap(values)
    assert values == [3, 1, 2]


def test_iteration_order_is_not_promised_but_items_are_all_there():
    heap = MinHeap([3, 1, 2])
    assert sorted(heap.items()) == [1, 2, 3]


# --- properties ----------------------------------------------------------------

def test_property_heapsort_equals_sorted():
    rng = random.Random(11)
    for _ in range(300):
        values = [rng.randint(-50, 50) for _ in range(rng.randint(0, 60))]
        heap = MinHeap()
        for v in values:
            heap.push(v)
        assert [heap.pop() for _ in range(len(values))] == sorted(values)


def test_property_invariant_holds_after_random_operations():
    """Mix pushes and pops; after each step the parent <= children rule holds
    and the result matches the standard library's heapq as a reference."""
    rng = random.Random(5)
    heap = MinHeap()
    reference = []
    for _ in range(5_000):
        if reference and rng.random() < 0.4:
            assert heap.pop() == heapq.heappop(reference)
        else:
            value = rng.randint(0, 1_000)
            heap.push(value)
            heapq.heappush(reference, value)
        assert heap.is_valid()
        assert len(heap) == len(reference)
        if reference:
            assert heap.peek() == reference[0]
