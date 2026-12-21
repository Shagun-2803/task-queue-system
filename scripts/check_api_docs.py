"""Check that API.md and the real API agree, in both directions.

    python scripts/check_api_docs.py        (exit code 1 if they differ)

- undocumented: a route the app serves that API.md has no heading for
- stale:        a heading in API.md for a route the app does not serve

Routes come from the app's OpenAPI schema (what FastAPI actually serves).
API.md documents an endpoint with a level-4 heading "#### METHOD /path",
path parameters written as in FastAPI ({task_id}). Headings inside fenced
code blocks are ignored. Runs in CI and as a test.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
HEADING = re.compile(r"^####\s+([A-Za-z]+)\s+(/\S*)\s*$")


def documented_endpoints(markdown: str) -> set:
    endpoints, in_code = set(), False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        match = None if in_code else HEADING.match(line)
        if match and match.group(1).lower() in HTTP_METHODS:
            endpoints.add((match.group(1).upper(), match.group(2)))
    return endpoints


def routes_of(openapi: dict) -> set:
    return {
        (method.upper(), path)
        for path, operations in openapi["paths"].items()
        for method in operations
        if method in HTTP_METHODS
    }


def compare(routes: set, documented: set) -> tuple:
    """(undocumented, stale), each sorted."""
    return sorted(routes - documented), sorted(documented - routes)


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from app.main import app

    undocumented, stale = compare(
        routes_of(app.openapi()),
        documented_endpoints((ROOT / "API.md").read_text(encoding="utf-8")),
    )
    for method, path in undocumented:
        print(f"undocumented: {method} {path} (add '#### {method} {path}' to API.md)")
    for method, path in stale:
        print(f"stale: API.md documents {method} {path}, which the app does not serve")
    if undocumented or stale:
        return 1
    print(f"API.md documents all {len(routes_of(app.openapi()))} endpoints.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
