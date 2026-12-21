"""A binary min-heap, written from scratch (no heapq).

The heap is a complete binary tree stored in a Python list:

    index:     0   1   2   3   4   5   6
    tree:          0
                 /   \\
                1     2
               / \\   / \\
              3   4 5   6

    parent(i) = (i - 1) // 2      left(i) = 2i + 1      right(i) = 2i + 2

Invariant: every parent is <= its children, so the smallest item is at
index 0.

    push  O(log n)  append at the end, then "sift up" while smaller than parent
    pop   O(log n)  take index 0, move the last item there, "sift down"
    peek  O(1)
    build O(n)      bottom-up heapify (sift down every non-leaf, last first)

Items only need to support "<" (numbers, strings, tuples, ...).
"""
from typing import Generic, Iterable, Optional, TypeVar

T = TypeVar("T")


class MinHeap(Generic[T]):
    def __init__(self, items: Optional[Iterable[T]] = None):
        self._data: list[T] = list(items) if items is not None else []
        # Bottom-up heapify: leaves are already heaps; fix each parent, from
        # the last parent ((n - 2) // 2) back to the root. Total work is O(n)
        # because most nodes are near the bottom and sift down only a little.
        for i in range((len(self._data) - 2) // 2, -1, -1):
            self._sift_down(i)

    def __len__(self) -> int:
        return len(self._data)

    def __bool__(self) -> bool:
        return bool(self._data)

    def push(self, item: T) -> None:
        self._data.append(item)
        self._sift_up(len(self._data) - 1)

    def peek(self) -> T:
        if not self._data:
            raise IndexError("peek from an empty heap")
        return self._data[0]

    def pop(self) -> T:
        if not self._data:
            raise IndexError("pop from an empty heap")
        last = self._data.pop()
        if not self._data:
            return last  # it was the only item
        smallest = self._data[0]
        self._data[0] = last
        self._sift_down(0)
        return smallest

    def items(self) -> list[T]:
        """A copy of the items, in heap (not sorted) order."""
        return list(self._data)

    def is_valid(self) -> bool:
        """Check the heap invariant (used by tests)."""
        data = self._data
        return all(not data[i] < data[(i - 1) // 2] for i in range(1, len(data)))

    # --- internals -------------------------------------------------------------

    def _sift_up(self, i: int) -> None:
        data = self._data
        item = data[i]
        while i > 0:
            parent = (i - 1) // 2
            if not item < data[parent]:
                break
            data[i] = data[parent]  # move the parent down one level
            i = parent
        data[i] = item

    def _sift_down(self, i: int) -> None:
        data = self._data
        n = len(data)
        item = data[i]
        while True:
            child = 2 * i + 1  # left child
            if child >= n:
                break
            right = child + 1
            if right < n and data[right] < data[child]:
                child = right  # pick the smaller child
            if not data[child] < item:
                break
            data[i] = data[child]  # move the child up one level
            i = child
        data[i] = item
