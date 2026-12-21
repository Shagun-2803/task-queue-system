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
  "max_retries": "integer (0-10, default: the task type's policy, e.g. 3 for default)"
}
```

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
task skips it without retrying.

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
