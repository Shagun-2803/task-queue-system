# Task Queue System Architecture

> **Note (fork):** this is the original project's architecture document. It
> describes the design before this fork's changes: here the API no longer
> sends tasks to Celery directly; a dispatcher does (by priority, within
> rate limits, after dependencies). The current diagrams are in the README's
> [Architecture](README.md#architecture) section.

## Overview

The Task Queue System is a distributed microservice for asynchronous task processing. It provides a REST API for submitting jobs and monitors their execution using a message queue backed by Redis and PostgreSQL for persistence.

## Architecture Components

### 1. API Layer (`app/api/`)

**Endpoints:**
- `health.py` - Health check and monitoring
- `tasks.py` - Task CRUD operations

**Responsibilities:**
- Handle HTTP requests/responses
- Input validation via Pydantic schemas
- Error handling and HTTP status codes
- Dependency injection for database sessions

### 2. Service Layer (`app/services/`)

**TaskService:**
- Business logic for task operations
- Database transaction management
- Celery task submission
- Retry and error handling

**Key Methods:**
- `create_task()` - Create and queue a new task
- `get_task()` / `get_tasks()` - Retrieve task data
- `update_task_status()` - Update task state
- `execute_task()` - Execute task logic
- `cancel_task()` - Cancel a running task
- `delete_task()` - Remove task from database

### 3. Data Models (`app/models/`)

**Task Model:**
```
id              - Primary key
name            - Task name
description     - Optional description
status          - Current task status (enum)
priority        - Task priority level (enum)
payload         - Task input data (JSON)
result          - Task output data (JSON)
error_message   - Error details if failed
retry_count     - Current retry count
max_retries     - Maximum retry attempts
celery_task_id  - Reference to Celery task
created_at      - Creation timestamp
updated_at      - Last update timestamp
started_at      - Execution start time
completed_at    - Execution end time
```

**Enumerations:**
- TaskStatus: pending, processing, completed, failed, cancelled
- TaskPriority: low, normal, high, critical

### 4. Worker Layer (`app/workers/`)

**Celery Configuration:**
- Message broker: Redis
- Result backend: Redis
- Serialization: JSON
- Tasks: Long-running job execution

**Task Processing:**
- Receives message from Redis queue
- Executes task logic
- Updates database with results
- Handles retries with exponential backoff

### 5. Schema Layer (`app/schemas/`)

**Pydantic Models:**
- `TaskCreate` - Incoming task creation payload
- `TaskUpdate` - Task status update payload
- `TaskResponse` - Outgoing task data
- `TaskListResponse` - Paginated task list
- `HealthResponse` - Health check response

### 6. Core Configuration (`app/core/`)

**Config Module:**
- Environment variable management
- Settings validation
- Application constants

**Database Module:**
- SQLAlchemy engine configuration
- Session factory
- Database dependency injection

## Data Flow

### Task Creation Flow

```
1. Client → POST /api/v1/tasks
   ↓
2. API validates request (TaskCreate schema)
   ↓
3. Service.create_task() executes:
   a. Create Task record in PostgreSQL
   b. Submit to Celery via Redis
   c. Update task with Celery task ID
   d. Return task response
   ↓
4. Response → Client with task_id
```

### Task Processing Flow

```
1. Celery worker polls Redis queue
   ↓
2. Worker receives task message
   ↓
3. process_task(task_id, payload)
   ↓
4. Execute business logic
   ↓
5. Update Task status in PostgreSQL
   ↓
6. Store result or error
   ↓
7. Task completion/failure
```

### Status Update Flow

```
Task State Transitions:
- pending → processing (when submitted to worker)
- processing → completed (on success)
- processing → failed (on error)
- pending/processing → cancelled (on cancellation)
- failed → pending (on retry)
```

## Technology Choices

### FastAPI
- Modern async framework
- Automatic OpenAPI documentation
- Built-in validation with Pydantic
- High performance with async support

### SQLAlchemy ORM
- Type-safe database operations
- Migration support via Alembic
- Relationship management
- Connection pooling

### Celery + Redis
- Distributed task queue
- Message persistence
- Automatic retries
- Task tracking and monitoring

### PostgreSQL
- ACID compliance for data integrity
- Scalable and mature
- JSON support for flexible data
- Good performance for moderate workloads

## Deployment Architecture

### Docker Compose Stack

```
┌─────────────────────────────────────┐
│        nginx/Load Balancer          │
└─────────────┬───────────────────────┘
              │
    ┌─────────┴─────────┬────────────┐
    │                   │            │
┌───▼────┐         ┌────▼────┐  ┌───▼────┐
│ API 1  │         │ API 2   │  │ API 3  │
└───┬────┘         └────┬────┘  └───┬────┘
    │                   │            │
    └─────────┬─────────┴────────────┘
              │
    ┌─────────┴──────────────────┬──────────┐
    │                            │          │
┌───▼────┐              ┌────────▼──┐  ┌───▼─────┐
│PostgreSQL│             │Redis      │  │Workers  │
│Database  │             │Queue      │  │Cluster  │
└──────────┘             └───────────┘  └─────────┘
```

### Horizontal Scaling

- **API Servers**: Scale horizontally with load balancer
- **Workers**: Scale independently based on queue depth
- **Database**: PostgreSQL replication for HA
- **Redis**: Sentinel for high availability

## Security Considerations

1. **Database**: Use strong credentials, connection pooling
2. **Redis**: Network isolation, authentication
3. **API**: Rate limiting, input validation
4. **Workers**: Resource limits, timeout protection
5. **Logging**: Sensitive data redaction

## Performance Optimizations

1. **Connection Pooling**: SQLAlchemy manages DB connections
2. **Async Processing**: Non-blocking API and task execution
3. **Indexing**: Task status and priority for fast queries
4. **Caching**: Redis caching for frequent operations
5. **Batch Operations**: Bulk task creation support

## Monitoring & Observability

- Health check endpoint for k8s probes
- Structured logging for troubleshooting
- Task metrics and statistics
- Error tracking and alerting
- Performance monitoring hooks

## Future Enhancements

1. Task dependencies and workflows
2. Scheduled task execution (Celery Beat)
3. Task result TTL and cleanup
4. Advanced filtering and search
5. WebSocket for real-time updates
6. Rate limiting and quotas
7. Multi-tenant support
8. Task event streaming
9. Integration with APM tools
10. GraphQL API alternative
