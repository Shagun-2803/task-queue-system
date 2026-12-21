# Task Queue System - API Documentation

## Base URL

```
http://localhost:8000/api/v1
```

## Authentication

Currently, no authentication is required. Future versions will support JWT tokens.

## Response Format

All responses are in JSON format.

### Success Response

```json
{
  "id": 1,
  "name": "task_name",
  "status": "completed",
  ...
}
```

### Error Response

```json
{
  "detail": "Error message describing what went wrong"
}
```

## Endpoints

### Service

#### GET /

Name and version of the API, and where the interactive docs are.

**Response:**
```json
{"message": "Task Queue System API", "version": "1.0.0", "docs": "/docs"}
```

---

### Health Check

#### GET /health

Check the health status of the application.

**Response:**
```json
{
  "status": "healthy",
  "database": "connected",
  "redis": "connected",
  "timestamp": "2024-01-15T10:30:00Z"
}
```

---

### Metrics

#### GET /metrics

Task counts per status, and latency percentiles (in seconds) over the
`window` most recently completed tasks.

**Query parameter:** `window` (1-10000, default 1000)

**Response:**
```json
{
  "tasks_by_status": {"pending": 0, "processing": 0, "completed": 19, "failed": 0, "cancelled": 0},
  "latency_seconds": {
    "window": 1000,
    "sample_size": 19,
    "queue_wait": {"count": 19, "p50": 0.455983, "p95": 2.13431, "max": 2.162337},
    "run_time":   {"count": 19, "p50": 0.005569, "p95": 0.013817, "max": 0.020992},
    "end_to_end": {"count": 19, "p50": 0.465549, "p95": 2.140345, "max": 2.166728}
  }
}
```

- `queue_wait`: created until first started (waiting for a worker, a
  rate-limit token or parent tasks)
- `run_time`: first started until completed (includes waits between retries)
- `end_to_end`: created until completed
- p50 is the typical task; p95 means 1 task in 20 is slower. Computed by
  hand (linear interpolation); see [docs/metrics-and-ci.md](docs/metrics-and-ci.md).

---

### Tasks

#### POST /api/v1/tasks

Create a new task.

**Request Body:**
```json
{
  "name": "string (required)",
  "description": "string (optional)",
  "payload": "object (optional)",
  "priority": "low | normal | high | critical (default: normal)",
  "task_type": "default | http_request | email | report (default: default)",
  "max_retries": "integer (0-10, default: the task type's policy, e.g. 3 for default)",
  "depends_on": "list of existing task ids (optional, max 50)"
}
```

`depends_on`: the task stays `pending` (not sent to a worker) until every
listed task is `completed`. Unknown ids, or a dependency that is already
`failed` or `cancelled` (so this task could never run), return `422`.
To create several new tasks that depend on each other, use
`POST /api/v1/workflows`.

`task_type` selects the retry policy: exponential backoff with full jitter
and a cap. An unknown type returns `422` listing the valid types. See
[docs/retry-backoff.md](docs/retry-backoff.md).

**Response:** `201 Created`
```json
{
  "id": 1,
  "name": "data_processing",
  "description": "Process user records",
  "status": "processing",
  "priority": "high",
  "payload": { "user_ids": [1, 2, 3] },
  "result": null,
  "error_message": null,
  "retry_count": 0,
  "max_retries": 3,
  "depends_on": [],
  "created_at": "2024-01-15T10:00:00Z",
  "updated_at": "2024-01-15T10:00:00Z",
  "started_at": "2024-01-15T10:00:01Z",
  "completed_at": null,
  "celery_task_id": "uuid-string"
}
```

**Example:**
```bash
curl -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "name": "email_campaign",
    "description": "Send campaign emails",
    "payload": {
      "campaign_id": 123,
      "recipient_count": 5000
    },
    "priority": "normal",
    "max_retries": 5
  }'
```

---

#### GET /api/v1/tasks

List all tasks with optional filtering.

**Query Parameters:**
- `skip` (integer): Number of records to skip (default: 0)
- `limit` (integer): Number of records to return (default: 100, max: 1000)
- `status` (string): Filter by status (pending, processing, completed, failed, cancelled).
  Any other value returns `422 Unprocessable Entity`.

Results are ordered by task id (oldest first), so pages do not overlap.

**Response:** `200 OK`
```json
{
  "total": 42,
  "skip": 0,
  "limit": 100,
  "items": [
    {
      "id": 1,
      "name": "task_name",
      "status": "completed",
      ...
    }
  ]
}
```

**Examples:**
```bash
# Get all tasks
curl http://localhost:8000/api/v1/tasks

# Get completed tasks
curl http://localhost:8000/api/v1/tasks?status=completed

# Pagination
curl http://localhost:8000/api/v1/tasks?skip=10&limit=20
```

---

#### GET /api/v1/tasks/{task_id}

Get details of a specific task.

**Parameter:**
- `task_id` (integer): Task ID

**Response:** `200 OK`
```json
{
  "id": 1,
  "name": "task_name",
  "status": "completed",
  ...
}
```

**Error Responses:**
- `404 Not Found`: Task does not exist

**Example:**
```bash
curl http://localhost:8000/api/v1/tasks/1
```

---

#### POST /api/v1/tasks/{task_id}/cancel

Cancel a pending or processing task. A processing task's code is not
interrupted, but its result is discarded and the task stays `cancelled`.
Cancelling an already cancelled task returns `200` with the task unchanged.
Every pending task that depends on it, directly or indirectly, is cancelled
too, with `error_message` "Cancelled: dependency task N cancelled". The same
happens when a task fails with no retries left ("... N failed").

**Parameter:**
- `task_id` (integer): Task ID

**Response:** `200 OK`
```json
{
  "id": 1,
  "name": "task_name",
  "status": "cancelled",
  "completed_at": "2024-01-15T10:05:00Z",
  ...
}
```

**Error Responses:**
- `404 Not Found`: Task does not exist
- `409 Conflict`: Task cannot be cancelled (already completed/failed)

**Example:**
```bash
curl -X POST http://localhost:8000/api/v1/tasks/1/cancel
```

---

#### DELETE /api/v1/tasks/{task_id}

Delete a task from the system, in any status. If it is still queued, its
Celery message is revoked; a worker that receives a message for a deleted
task skips it without retrying. Deleting an unfinished task cancels the
tasks that depend on it ("... N was deleted"), so they do not run without
it. Deleting a completed task does not affect them.

**Parameter:**
- `task_id` (integer): Task ID

**Response:** `204 No Content`

**Error Responses:**
- `404 Not Found`: Task does not exist

**Example:**
```bash
curl -X DELETE http://localhost:8000/api/v1/tasks/1
```

---

### Workflows

#### POST /api/v1/workflows

Create several tasks with dependencies between them in one request: all
or nothing. Each task has the fields of `POST /api/v1/tasks`, plus:

- `key` (required): a name for the task inside this request only,
  `[A-Za-z0-9_.-]`, 1-50 characters, unique in the workflow
- `after`: keys of tasks in this workflow that must complete first

**Request Body:**
```json
{
  "tasks": [
    {"key": "report", "name": "build report", "after": ["sales", "stock"]},
    {"key": "sales",  "name": "load sales",   "after": ["fetch"]},
    {"key": "stock",  "name": "load stock",   "after": ["fetch"]},
    {"key": "fetch",  "name": "fetch data"}
  ]
}
```

**Response:** `201 Created`. The tasks come parents first (a topological
order), each with its `key`, and the ids follow that order:
```json
{
  "tasks": [
    {"key": "fetch",  "id": 16, "depends_on": [],       "status": "pending", ...},
    {"key": "sales",  "id": 17, "depends_on": [16],     "status": "pending", ...},
    {"key": "stock",  "id": 18, "depends_on": [16],     "status": "pending", ...},
    {"key": "report", "id": 19, "depends_on": [17, 18], "status": "pending", ...}
  ]
}
```
(In eager mode they have already run, so they are `completed`.)

**Error Responses (nothing is created):**
- `422` with `detail.cycle` if the dependencies form a cycle:
  ```json
  {"detail": {"message": "dependency cycle: 'a' -> 'c' -> 'b' -> 'a' (each depends on the next)",
              "cycle": ["a", "c", "b", "a"]}}
  ```
- `422` for an unknown key in `after`, a duplicate key, an invalid
  `depends_on`, or 0 or more than 100 tasks

See [docs/task-dependencies.md](docs/task-dependencies.md).

---

### Cron

#### GET /api/v1/cron/next

Check a cron expression and preview when it would run (UTC).

**Query parameters:**
- `expression` (required): 5 fields `minute hour day-of-month month
  day-of-week`, or a macro (`@hourly`, `@daily`, `@weekly`, `@monthly`,
  `@yearly`). Supports lists, ranges, steps, and names (`JAN`, `MON`).
- `after` (optional, default now): ISO 8601 date-time. Without an offset it
  is taken as UTC.
- `count` (optional, 1-100, default 5)

**Example:**
```bash
curl -G http://localhost:8000/api/v1/cron/next \
  --data-urlencode "expression=0 0 13 * FRI" \
  --data-urlencode "after=2026-11-01T00:00:00Z" -d count=3
```
```json
{"expression": "0 0 13 * FRI",
 "next_runs": ["2026-11-06T00:00:00Z", "2026-11-13T00:00:00Z", "2026-11-20T00:00:00Z"]}
```
(The 13th **or** any Friday: when both day fields are restricted, cron
matches either.)

**Error:** `422`, saying what is wrong and where:
```json
{"detail": {"message": "never matches: day-of-month 30 never occurs in FEB",
            "expression": "* * 30 2 *", "position": 4, "length": 2,
            "pointer": "* * 30 2 *\n    ^^"}}
```

See [docs/cron.md](docs/cron.md).

---

## Status Codes

| Code | Meaning |
|------|---------|
| 200 | Success |
| 201 | Created |
| 204 | No Content |
| 400 | Bad Request |
| 404 | Not Found |
| 409 | Conflict (e.g. cancelling a finished task) |
| 422 | Validation error (invalid body, query or path parameter) |
| 500 | Internal Server Error |

## Rate Limiting

Currently, no rate limiting is implemented. Future versions may implement request rate limiting.

## Pagination

Use `skip` and `limit` parameters for pagination:
- `skip`: Starting position (0-based)
- `limit`: Number of items (max 1000)

## Error Handling

All errors return a JSON response with a `detail` field:

```json
{
  "detail": "Task 999 not found"
}
```

## WebAPI Interactive Documentation

Access interactive API documentation at:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

## Task Status Workflow

```
pending ──(dispatcher)──→ sent to Celery (dispatched_at set)
   │
pending ──→ processing ──→ completed
   ▲                  ├──→ failed      (no retries left)
   └──── (retry) ─────┘                (retries left: retry_count + 1)

pending / processing ──(cancel)──→ cancelled
```

With a real broker, a new task stays `pending` with `dispatched_at: null`
until the dispatcher sends it. That happens in priority order (aged by waiting
time), while worker slots are free and the task type's rate limit allows.
In eager mode it is sent immediately. See
[docs/priority-scheduling.md](docs/priority-scheduling.md).

Each task is retried at most `max_retries` times (0-10, default from its
`task_type` policy), waiting a random delay in [0, ceiling) before retry n,
where ceiling = min(max_delay, base_delay × multiplier^(n−1)).

## Examples

### Create and Monitor a Task

```bash
# 1. Create task
TASK_ID=$(curl -s -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "name": "data_import",
    "payload": {"file": "data.csv"},
    "priority": "high"
  }' | jq '.id')

# 2. Check status
curl http://localhost:8000/api/v1/tasks/$TASK_ID | jq '.status'

# 3. Get full details
curl http://localhost:8000/api/v1/tasks/$TASK_ID | jq '.'

# 4. Cancel if needed
curl -X POST http://localhost:8000/api/v1/tasks/$TASK_ID/cancel
```

### Batch Operations

```bash
# Create multiple tasks
for i in {1..10}; do
  curl -X POST http://localhost:8000/api/v1/tasks \
    -H "Content-Type: application/json" \
    -d "{\"name\": \"task_$i\", \"priority\": \"normal\"}"
done

# Monitor all processing tasks
curl http://localhost:8000/api/v1/tasks?status=processing | jq '.items | length'
```
