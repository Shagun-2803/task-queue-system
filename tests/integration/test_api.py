"""Integration tests for task API endpoints."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.core.database import Base, get_db


@pytest.fixture
def test_db():
    """Create a test database."""
    database_url = "sqlite:///./test.db"
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False},
    )
    
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
    
    app.dependency_overrides[get_db] = override_get_db
    yield
    
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(test_db):
    """Create a test client."""
    return TestClient(app)


def test_root(client: TestClient):
    """Test root endpoint."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["message"] == "Task Queue System API"


def test_create_task(client: TestClient):
    """Test creating a task."""
    payload = {
        "name": "Test Task",
        "description": "Test Description",
        "payload": {"key": "value"},
        "priority": "high",
    }
    
    response = client.post("/api/v1/tasks", json=payload)
    
    assert response.status_code == 201
    assert response.json()["name"] == "Test Task"
    assert response.json()["status"] == "processing"


def test_get_task(client: TestClient):
    """Test getting a task."""
    # Create a task first
    payload = {
        "name": "Test Task",
        "description": "Test Description",
        "priority": "normal",
    }
    
    create_response = client.post("/api/v1/tasks", json=payload)
    task_id = create_response.json()["id"]
    
    # Get the task
    response = client.get(f"/api/v1/tasks/{task_id}")
    
    assert response.status_code == 200
    assert response.json()["id"] == task_id
    assert response.json()["name"] == "Test Task"


def test_list_tasks(client: TestClient):
    """Test listing tasks."""
    # Create multiple tasks
    for i in range(3):
        payload = {
            "name": f"Task {i}",
            "priority": "normal",
        }
        client.post("/api/v1/tasks", json=payload)
    
    # List tasks
    response = client.get("/api/v1/tasks")
    
    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert len(response.json()["items"]) == 3


def test_cancel_task(client: TestClient):
    """Test cancelling a task."""
    # Create a task
    payload = {
        "name": "Test Task",
        "priority": "normal",
    }
    
    create_response = client.post("/api/v1/tasks", json=payload)
    task_id = create_response.json()["id"]
    
    # Cancel the task
    response = client.post(f"/api/v1/tasks/{task_id}/cancel")
    
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_delete_task(client: TestClient):
    """Test deleting a task."""
    # Create a task
    payload = {
        "name": "Test Task",
        "priority": "normal",
    }
    
    create_response = client.post("/api/v1/tasks", json=payload)
    task_id = create_response.json()["id"]
    
    # Delete the task
    response = client.delete(f"/api/v1/tasks/{task_id}")
    
    assert response.status_code == 204
    
    # Verify task is deleted
    get_response = client.get(f"/api/v1/tasks/{task_id}")
    assert get_response.status_code == 404
