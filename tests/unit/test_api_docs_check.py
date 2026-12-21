"""scripts/check_api_docs.py: every API route is documented in API.md, and
everything API.md documents exists."""
from scripts.check_api_docs import compare, documented_endpoints, main, routes_of

API_MD = """
# API

#### GET /health
text

#### POST /api/v1/tasks
```bash
#### GET /not/a/heading/inside/code   <- ignored: inside a code block
```
####   delete   /api/v1/tasks/{task_id}
"""


def test_documented_endpoints_are_read_from_level_4_headings():
    assert documented_endpoints(API_MD) == {
        ("GET", "/health"),
        ("POST", "/api/v1/tasks"),
        ("DELETE", "/api/v1/tasks/{task_id}"),
    }


def test_routes_are_read_from_the_openapi_schema():
    schema = {"paths": {
        "/a": {"get": {}, "post": {}},
        "/b/{id}": {"delete": {}, "parameters": []},   # not a method
    }}
    assert routes_of(schema) == {("GET", "/a"), ("POST", "/a"), ("DELETE", "/b/{id}")}


def test_compare_reports_both_directions():
    undocumented, stale = compare(
        routes={("GET", "/a"), ("GET", "/b")},
        documented={("GET", "/b"), ("GET", "/old")},
    )
    assert undocumented == [("GET", "/a")]
    assert stale == [("GET", "/old")]


def test_in_sync_is_empty():
    assert compare({("GET", "/a")}, {("GET", "/a")}) == ([], [])


def test_the_real_api_md_matches_the_real_app(capsys):
    """The check itself, as a test: fails when an endpoint is added or
    removed without updating API.md."""
    exit_code = main()
    output = capsys.readouterr().out
    assert exit_code == 0, output
    assert "API.md documents all" in output
