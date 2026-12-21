# Task dependencies (a DAG)

## What

A task can wait for other tasks: it runs only after all of them have
**completed**. The tasks and their "waits for" edges form a **directed
acyclic graph (DAG)**.

- **`app/dag/graph.py`** holds pure functions, written from scratch and
  unit-tested:
  - Kahn's algorithm for a topological order.
  - Cycle detection that returns the actual cycle.
  - A descendant search.
- **`task_dependencies` table** (migration 0004) stores the edges.
- **`depends_on`** on `POST /api/v1/tasks` makes a task wait for existing
  tasks.
- **`POST /api/v1/workflows`** creates several tasks that depend on each
  other, all or nothing. A cycle is rejected with its path.
- **Failure propagation:** when a task fails for good, is cancelled, or is
  deleted unfinished, every task downstream of it is cancelled.

```
        fetch            POST /api/v1/workflows
        /   \              {"key": "fetch"}
    sales   stock          {"key": "sales",  "after": ["fetch"]}
        \   /              {"key": "stock",  "after": ["fetch"]}
        report             {"key": "report", "after": ["sales", "stock"]}
```

## Storage

```
task_dependencies(task_id, depends_on_id)   -- "task_id waits for depends_on_id"
  PRIMARY KEY (task_id, depends_on_id)      -- the same edge cannot exist twice
  both FOREIGN KEY -> tasks.id ON DELETE CASCADE
  INDEX on depends_on_id                    -- "who waits for X?" when X fails
```

- An **edge table** (an adjacency list in SQL) is the standard way to store
  a graph in a relational database. It handles any number of parents per
  task, and the database checks that both ends exist.
- The primary key's first column, `task_id`, already serves "what does task
  T wait for?". The extra index serves the opposite direction.
- **SQLite caveat:** SQLite ignores foreign keys unless
  `PRAGMA foreign_keys=ON` is set on every connection. `app/core/database.py`
  does that. A test checks it, and the test fails with the pragma off.

## Kahn's algorithm

The input is `{node: [parents]}`.

1. `in_degree[n]` = the number of distinct parents of *n*.
2. Every node with in-degree 0 is *ready*.
3. Repeat:
   - Take a ready node and append it to the order.
   - Decrease the in-degree of each of its children by 1.
   - A child that reaches 0 becomes ready.
4. If nodes are left that were never taken, the graph has a cycle.

**Cost:** each node is taken once, and each edge is followed once, so it is
**O(V + E)**.

**Why it's correct:** a node becomes ready only when all its parents are
already in the order. A node on a cycle waits for a parent that waits
(through the cycle) for it, so its in-degree never reaches 0.

**Ties:** ready nodes sit in the `MinHeap` from Task 3, keyed by their
position in the input. Among tasks that are ready at the same time, the
earlier-listed one goes first, so the same input always gives the same
order. Using a heap makes this O((V + E) log V) instead of O(V + E). That
doesn't matter for a 100-task workflow, and determinism is worth it.

### Reporting the actual cycle, not only "there is one"

When Kahn's algorithm stops early, the leftover ("stuck") nodes include
the cycle, but also everything downstream of it. In `a ↔ b`, `c → a`,
the stuck nodes are a, b and c, but c is not on the cycle.

To extract the cycle:
- Every stuck node still has at least one **stuck parent**; that's why its
  in-degree never reached 0.
- So start at any stuck node and keep stepping to a stuck parent. This can
  go on forever, but there are finitely many nodes, so the walk must visit
  some node twice.
- The part of the walk from that node's first visit is a cycle.

The API returns it as `"cycle": ["a", "c", "b", "a"]`, so the client sees
exactly which edges to remove. A property test adds a random back edge to
300 random DAGs and checks that every reported cycle is real: each node
really depends on the next one.

## Why only workflows check for cycles

A single `POST /api/v1/tasks` can't create a cycle:
- The new task only points to tasks that **already exist**.
- Nothing can point to the new task yet, because it doesn't exist.
- A cycle needs a path back into the new task, and there is none.

Cycles are only possible when several new tasks refer to each other. So
`POST /api/v1/workflows` runs Kahn's algorithm before writing anything, and
a single create doesn't need to.

A single create still checks the parents it names:
- **Unknown id:** `422`.
- **Parent already `failed` or `cancelled`:** `422`, because the child could
  never run.

## Creating a workflow: all or nothing

1. **Topological order of the keys.** An unknown key or a cycle is a `422`
   before any write.
2. **Build and `flush()` (INSERT) each task in that order.** A parent
   therefore gets its id before its children refer to it.
   - When I tried this on the live server first, I used `add_all`, which
     let SQLAlchemy choose the INSERT order. A child (`report`, id 14) got
     a smaller id than one of its parents (`stock`, id 15).
   - Correctness was fine, but my docstring claimed otherwise. A test now
     checks that ids follow dependency order.
3. **One commit.** Any error rolls back.
   - Because of the flushes, rows already exist in the transaction before
     the commit.
   - The API test passed even without the rollback, because the request's
     session is closed afterwards anyway. So I added a service-level test
     where the caller commits again after the error. It fails without the
     rollback.

## Scheduling: children wait

The dispatcher (Task 3) only considers a pending task if no parent is
unfinished:

```sql
... WHERE status = 'PENDING' AND dispatched_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM task_dependencies d JOIN tasks p ON p.id = d.depends_on_id
                      WHERE d.task_id = tasks.id AND p.status <> 'COMPLETED')
```

This is the online version of Kahn's algorithm: "all parents completed" is
"in-degree 0".
- **Blocked tasks use no worker slot and no rate-limit token.** A test
  checks that a blocked critical `email` doesn't take the only token from a
  runnable low-priority one.
- **Once runnable, the aged priority order applies.** A child's age counts
  from its creation, so a child that waited a long time for its parents
  has already gained priority.
- **Eager mode** (no separate dispatcher process): each tick runs what it
  sends, which can unblock children. So `create_task` ticks until a tick
  sends nothing, roughly one tick per level of the graph.

## Failure propagation

A task whose parent can never complete would wait forever. This happens
when the parent:
- **failed** with no retries left,
- was **cancelled**, or
- was **deleted** before it finished.

In all three cases, `_cancel_descendants(task_id, reason)`:
1. Finds everything downstream with `descendants()`. That's a
   breadth-first search that asks for the children of a whole *level* at
   once: one query per level of the graph, not one per task.
2. Cancels the `PENDING` ones in **one** conditional UPDATE, with
   `error_message = "Cancelled: dependency task 7 failed"`.

Design decisions:
- **Cancelled, not failed:** these tasks never ran. Counting them as
  failures would make failure counts and alerts lie.
- **Only `PENDING` tasks change.** A descendant can't be running: it would
  need all its parents completed, and this one never did. A descendant
  already cancelled keeps its own reason.
- **A failure with retries left doesn't cascade.** The parent is only
  waiting for its next attempt.
- **Ancestors and siblings are untouched.** In the diamond, if `sales`
  fails, then `report` is cancelled, while `stock` still runs and `fetch`
  stays completed. Independent work isn't thrown away.
- **Delete:** `ON DELETE CASCADE` removes the deleted task's edges. Without
  extra code, its children would suddenly have no unfinished parent and
  would run, although the parent never did. So deleting an *unfinished*
  task first cancels its descendants. Deleting a *completed* task changes
  nothing for them: their condition was already met.

## Honest limitations

- **A race between creating a child and its parent failing, now
  self-healing:**
  1. The API checks that the parent isn't failed.
  2. The worker marks the parent failed and cancels its descendants.
  3. The API commits the new child.

  The child missed the cascade. A crash between the two commits ("parent
  failed", then "descendants cancelled") leaves the same state.

  **Fix:** at the start of every tick, the dispatcher runs
  `cancel_orphaned_tasks()`.
  - It is one join query that finds failed or cancelled parents which
    still have `pending` children, and runs the normal cascade for each.
  - It runs before the free-slot check, so it repairs even when all
    workers are busy.
  - Such a child is cancelled within one tick (0.5 s by default). It can
    never run in the meantime, because its parent isn't `completed`.

  The race is therefore *repaired*, not *prevented*. Preventing it would
  need row locks (`SELECT ... FOR UPDATE` on the parents while creating),
  which SQLite doesn't support. A repair loop also covers crashes, which
  locks wouldn't.
- **One query per level:** a chain 1,000 deep needs 1,000 queries. A
  PostgreSQL recursive CTE (`WITH RECURSIVE`) would do it in one query.
  The level-by-level BFS is kept because it works on SQLite too and is
  explainable line by line.
- **No re-running a failed branch:** after fixing the cause, you create
  the downstream tasks again. There's no "retry the workflow" yet.
- **Limits:** at most 100 tasks per workflow and 50 dependencies per task.
  Both are arbitrary but keep a single request bounded.
- **Not tested:** dependencies with a real Redis and worker, and
  PostgreSQL. Migration 0004's PostgreSQL DDL was only checked offline
  (`alembic upgrade --sql`).

## Tests

| File | Tests | What |
|---|---|---|
| `unit/test_dag.py` | 22 | chain, diamond, ties, self-loop, 2- and 3-cycles inside larger graphs (only the cycle reported), unknown nodes, 300 random DAGs plus 300 with a back edge (properties), descendants including on a cycle |
| `integration/test_dependency_storage.py` | 6 | primary key, relationship, foreign keys enforced on SQLite, cascade on delete, no duplicate edge |
| `integration/test_dependencies_api.py` | 10 | `depends_on` validation, child waits for its parent, two parents, blocked tasks use no slots or tokens |
| `integration/test_dependency_failures.py` | 15 | chain and diamond failure, retries left, unrelated tasks, cancel and delete cascades (4 fail on the code before that fix); the dispatcher sweep repairing a missed cascade, also with no free slot (5, all failed before the sweep) |
| `integration/test_workflows_api.py` | 15 | dependency order and ids, cycle path, keys, all-or-nothing including the rollback, a failing branch |
