"""List every API route of the three applications and every screen of the web app, and match them.

Run with the settings loaded: `set -a; . ./.env; set +a; .venv/bin/python scripts/validation/inventory.py`.
Writes docs/validation/INVENTORY.md. Nothing here starts a server or touches a database.

A route is "called" when a page or component of the web app names its path. A call with no route
behind it is listed as a broken call. Routes no screen calls are listed too: some are for scripts,
devices or other services, which the table says where known.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (
    "apps/textileflow/backend",
    "apps/visionqc/backend",
    "apps/factorytrack/backend",
    "packages/contracts",
    "packages/integration",
):
    sys.path.insert(0, str(ROOT / path))

WEB = ROOT / "apps/textileflow/frontend/src"
OUT = ROOT / "docs/validation/INVENTORY.md"

# Paths that the web app sends to another service, by prefix (see vite.config.ts).
PREFIX = {"textileflow": "/api/v1", "visionqc": "/vqc", "factorytrack": "/ft"}


class Route:
    """One documented operation: method, path and the handler's operation id."""

    def __init__(self, method: str, path: str, handler: str) -> None:
        self.method, self.path, self.handler = method, path, handler


def load_apps() -> dict[str, list[Route]]:
    """Read routes from each app's OpenAPI schema; FastAPI keeps included routers in wrappers."""
    from factorytrack.api import create_app as factorytrack
    from textileflow.api.app import create_app as textileflow
    from visionqc.api import create_app as visionqc

    apps = {"textileflow": textileflow(), "visionqc": visionqc(), "factorytrack": factorytrack()}
    out: dict[str, list[Route]] = {}
    for name, app in apps.items():
        schema = app.openapi()
        out[name] = [
            Route(method.upper(), path, op.get("operationId", "").split("_api_v1")[0])
            for path, ops in schema["paths"].items()
            for method, op in ops.items()
        ]
    return out


CALL = re.compile(
    r"""(?:api|useApi)(?:<[^(]*>)?\(\s*(`[^`]*`|"[^"]*")(?:\s*,\s*([^,)]+))?(?:\s*,\s*"(\w+)")?"""
)


PROP = re.compile(r"""path=\{?[`"](/[a-z][^`"]*)|(?:src|href)=\{?[`"](/(?:api/v1|vqc|ft)/[^`"]*)""")


def web_calls() -> list[tuple[str, str, str]]:
    """(file, method guess, path) for every api()/useApi() call with a literal path."""
    calls = []
    for file in sorted(WEB.rglob("*.tsx")) + sorted(WEB.rglob("*.ts")):
        text = file.read_text()
        consts = dict(re.findall(r"const (\w+) = \"(/(?:vqc|ft)[^\"]*)\"", text))
        for match in CALL.finditer(text):
            raw = match.group(1)[1:-1]
            for name, value in consts.items():
                raw = raw.replace("${" + name + "}", value)
            raw = re.sub(r"\$\{[^}]*\}", "X", raw)
            if not raw.startswith("/"):
                continue
            body, method = match.group(2), match.group(3)
            verb = method or ("POST" if body and body.strip() not in ("undefined",) else "GET")
            if match.group(0).startswith("useApi"):
                verb = "GET"
            calls.append((str(file.relative_to(ROOT)), verb, raw.split("?")[0]))
        # Paths handed to shared list and form components, links to files and image sources.
        for match in PROP.finditer(text):
            raw = re.sub(r"\$\{[^}]*\}", "X", match.group(1) or match.group(2)).removeprefix("/api/v1")
            calls.append((str(file.relative_to(ROOT)), "ANY", raw.split("?")[0]))
    return calls


def app_of(path: str) -> tuple[str, str]:
    if path.startswith("/vqc/"):
        return "visionqc", path.removeprefix("/vqc")
    if path.startswith("/ft/"):
        return "factorytrack", path.removeprefix("/ft")
    return "textileflow", "/api/v1" + path


def route_matches(route_path: str, call_path: str) -> bool:
    """Segment by segment; a route parameter and a computed segment (X) each match anything."""
    route, call = route_path.strip("/").split("/"), call_path.strip("/").split("/")
    if len(route) != len(call):
        return False
    return all(r == c or r.startswith("{") or c == "X" for r, c in zip(route, call, strict=True))


def screens() -> list[tuple[str, str]]:
    main = (WEB / "main.tsx").read_text()
    return re.findall(r'path: "([^"]+)", Component: (\w+)', main)


def main() -> None:
    routes = load_apps()
    calls = web_calls()
    called: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    broken = []
    for file, verb, path in calls:
        app, full = app_of(path)
        hits = [r for r in routes[app] if route_matches(r.path, full)]
        exact = [r for r in hits if r.method == verb or verb == "ANY"]
        if not hits:
            broken.append((file, verb, path))
            continue
        for r in exact or hits:
            called[(app, r.method, r.path)].append(file.split("/")[-1])

    lines = [
        "# Inventory of routes and screens",
        "",
        "Generated by `scripts/validation/inventory.py` from the code; do not edit by hand.",
        "A route is marked *called* when a page of the web app names its path. Routes for scripts,",
        "devices, the relay or other services are not called by a page and are marked so.",
        "The match reads source text: a call whose path or method is computed at run time (the shared",
        "record form's PATCH and DELETE, image URLs built from a constant) also shows as *no page*.",
        "*Broken* means the reverse, a page naming a path that no route serves, and is the figure to check.",
        "",
    ]
    total = 0
    for app, items in routes.items():
        lines += [
            f"## {app} API ({len(items)} routes)",
            "",
            "| Method | Path | Handler | Called by |",
            "|---|---|---|---|",
        ]
        for r in sorted(items, key=lambda r: (r.path, r.method)):
            total += 1
            by = sorted(set(called.get((app, r.method, r.path), [])))
            lines.append(
                f"| {r.method} | `{r.path}` | `{r.handler}` | {', '.join(by) if by else 'no page'} |"
            )
        lines.append("")
    lines += ["## Web app screens", "", "| Path | Component |", "|---|---|"]
    lines += [f"| `/{p}` | {c} |" if p != "/" else f"| `/` | {c} |" for p, c in screens()]
    lines += ["", "## Calls from the web app with no route behind them", ""]
    lines += [f"- `{f}`: {v} `{p}`" for f, v, p in broken] or ["None found."]
    lines += [
        "",
        f"Totals: {total} route methods, {len(calls)} literal calls in the web app, {len(broken)} broken.",
        "",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines))
    print(f"{total} route methods, {len(calls)} calls, {len(broken)} broken -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
