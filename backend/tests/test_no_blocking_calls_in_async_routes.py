"""An `async def` route that calls the (synchronous) database client directly stops the whole server while it waits.
Measured on 22 Dec 2026: five chat requests made /health wait 3.3 s. This guard reads the source of every route."""
import ast
from pathlib import Path

import pytest

ROUTES = sorted((Path(__file__).resolve().parents[1] / "app" / "api" / "routes").glob("*.py"))
# clients and helpers that talk to the database (or build a client) synchronously
CLIENT_BUILDERS = {"get_authed_client", "get_supabase_admin_client", "new_public_client", "server_writer"}


def _own_nodes(fn: ast.AST):
    """Everything in the function body except nested functions (a returned closure runs later, not here)."""
    for child in ast.iter_child_nodes(fn):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield child
            yield from _own_nodes(child)


def _calls_database(fn: ast.AST) -> bool:
    for n in _own_nodes(fn):
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute) and n.func.attr == "execute":
                return True
            if isinstance(n.func, ast.Name) and n.func.id in CLIENT_BUILDERS:
                return True
    return False


def blocking_calls(source: str) -> list[str]:
    tree = ast.parse(source)
    sync = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and _calls_database(n)}
    sync |= CLIENT_BUILDERS | {"build_case_context", "build_patient_state", "persist_workflow", "record_emergency_checkpoint"}
    found = []

    def visit(node, inside):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.Lambda, ast.FunctionDef)):
                continue                        # runs wherever it is called: handed to a worker thread, or caught by name
            if isinstance(child, ast.Call):
                f = child.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name == "execute" or (isinstance(f, ast.Name) and name in sync):
                    found.append(f"{inside}:{child.lineno} {name}()")
            visit(child, inside)
    for n in ast.walk(tree):
        if isinstance(n, ast.AsyncFunctionDef):
            visit(n, n.name)
    return found


@pytest.mark.parametrize("path", ROUTES, ids=lambda p: p.stem)
def test_no_async_route_blocks_the_event_loop(path):
    assert blocking_calls(path.read_text()) == []


def test_the_guard_sees_a_blocking_call():
    bad = "def h(c):\n    return c.table('x').execute()\nasync def r(c):\n    c.table('y').execute()\n    h(c)\n"
    good = "import asyncio\ndef h(c):\n    return c.table('x').execute()\nasync def r(c):\n    await asyncio.to_thread(h, c)\n"
    assert len(blocking_calls(bad)) == 2 and blocking_calls(good) == []
