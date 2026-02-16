# Contributing Guide

We appreciate your interest in contributing! Here's how you can help.

## Development Setup

1. **Fork and clone the repository**
   ```bash
   git clone https://github.com/yourusername/task-queue-system.git
   cd task-queue-system
   ```

2. **Create a virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up environment variables**
   ```bash
   cp .env.example .env
   ```

5. **Start services with Docker Compose**
   ```bash
   docker-compose up -d postgres redis
   ```

6. **Create database tables**
   ```bash
   python -c "from app.core.database import Base, engine; Base.metadata.create_all(bind=engine)"
   ```

## Code Style

- **Formatting**: Use Black for code formatting
  ```bash
  black .
  ```

- **Import sorting**: Use isort
  ```bash
  isort .
  ```

- **Linting**: Use flake8
  ```bash
  flake8 app tests
  ```

- **Type checking**: Use mypy
  ```bash
  mypy app
  ```

## Testing

All changes must include tests.

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=app tests/

# Run specific test
pytest tests/unit/test_task_service.py::test_create_task
```

Maintain above 80% code coverage.

## Commit Guidelines

- Use clear, descriptive commit messages
- Reference issues: `Fixes #123` or `Related to #456`
- Keep commits focused on one change

## Pull Request Process

1. Create a feature branch: `git checkout -b feature/description`
2. Make your changes and commit
3. Write or update tests
4. Run all checks:
   ```bash
   black . && isort . && flake8 app tests && mypy app && pytest
   ```
5. Push to your fork
6. Create a Pull Request with detailed description

## Reporting Issues

When reporting bugs, please include:
- Clear description of the issue
- Steps to reproduce
- Expected vs. actual behavior
- Python version and environment details
- Any relevant logs or error messages

## Feature Requests

- Describe the feature and its use case
- Explain the expected behavior
- Consider performance and security implications

## License

By contributing, you agree that your contributions will be licensed under the MIT License.

## Questions?

Feel free to open an issue or reach out to the maintainers.
