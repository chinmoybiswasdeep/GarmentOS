"""Check compose.yaml and its Dockerfiles without Docker. It does not build or start anything.

    .venv/bin/python scripts/validation/compose_check.py     (exit 1 if a check fails)

What it checks: the file parses as YAML; every setting it reads is named in .env.example; every Dockerfile
exists and every path it copies exists; host folders it mounts exist or are named as made by a make target;
every dependency is a service that runs in the same profiles; ports bind to 127.0.0.1 only; no secret is
written into the file; nginx forwards only to services that exist; each command's Python entry point and
each migration folder exists. What it cannot check: that images build, that the base images exist, that
containers start, or that the stack works.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
MADE_BY = {".tools/models/embed": "make models", ".data/visionqc/models": "make fit-vision"}


def main() -> int:
    problems: list[str] = []
    notes: list[str] = []
    text = (ROOT / "compose.yaml").read_text()
    compose = yaml.safe_load(text)
    services: dict = compose["services"]

    named = set(re.findall(r"^([A-Z0-9_]+)=", (ROOT / ".env.example").read_text(), re.M))
    for var in sorted(set(re.findall(r"\$\{([A-Z0-9_]+)", text))):
        if var not in named:
            problems.append(f"setting {var} is not listed in .env.example")

    for name, s in services.items():
        build = s.get("build")
        if build:
            dockerfile = ROOT / build.get("context", ".") / build["dockerfile"]
            if not dockerfile.exists():
                problems.append(f"{name}: {build['dockerfile']} is missing")
            else:
                for line in dockerfile.read_text().splitlines():
                    m = re.match(r"COPY\s+(?!--from)(\S+)\s+\S+", line)
                    if m and not any(ROOT.glob(m[1])):
                        problems.append(f"{build['dockerfile']}: COPY source {m[1]} is missing")
        for volume in s.get("volumes", []):
            source = volume.split(":")[0]
            if source.startswith("./"):
                path = source[2:]
                if not (ROOT / path).exists():
                    if path in MADE_BY:
                        notes.append(
                            f"{name}: mounts {path}, made by `{MADE_BY[path]}`; absent on this checkout"
                        )
                    else:
                        problems.append(f"{name}: mounts {path}, which does not exist")
            elif source not in (compose.get("volumes") or {}):
                problems.append(f"{name}: named volume {source} is not declared")
        for port in s.get("ports", []):
            if not str(port).startswith("127.0.0.1:"):
                problems.append(f"{name}: port {port} is not bound to 127.0.0.1")
        profiles = set(s.get("profiles", []))
        for dep in s.get("depends_on", {}):
            if dep not in services:
                problems.append(f"{name}: depends on unknown service {dep}")
            elif profiles - {"seed"} and not (profiles - {"seed"}) <= set(services[dep].get("profiles", [])):
                problems.append(f"{name}: depends on {dep}, which does not run in all of {sorted(profiles)}")
        for key, value in (s.get("environment") or {}).items():
            if re.search(r"SECRET|PASSWORD", key) and "${" not in str(value):
                problems.append(f"{name}: {key} is written into the file instead of read from .env")
        command = " ".join(map(str, s.get("command") or []))
        for module in re.findall(r"--factory\s+([\w.]+):", command):
            if importlib.util.find_spec(module) is None:
                problems.append(f"{name}: entry point module {module} cannot be found")
        for folder in re.findall(r"cd /app/(\S+) && alembic", command):
            if not (ROOT / folder / "alembic.ini").exists():
                problems.append(f"{name}: no alembic.ini in {folder}")
        for script in re.findall(r"/app/(scripts/\S+\.py)", command):
            copied = (ROOT / "infrastructure/docker/python-services.Dockerfile").read_text()
            if script not in copied:
                problems.append(f"{name}: runs {script}, which the image does not copy")

    nginx = (ROOT / "infrastructure/docker/textileflow-web.nginx.conf").read_text()
    for host in set(re.findall(r"http://([a-z-]+):\d+", nginx)):
        if host not in services:
            problems.append(f"nginx forwards to {host}, which is not a service")
    if "resolver" not in nginx:
        problems.append("nginx resolves upstreams at start-up; the textileflow profile lacks two of them")

    print(
        f"compose.yaml: {len(services)} services; profiles "
        + ", ".join(sorted({p for s in services.values() for p in s.get("profiles", [])}))
    )
    for n in notes:
        print(f"note: {n}")
    for p in problems:
        print(f"PROBLEM: {p}")
    print(
        f"{len(problems)} problems. Not checked: building images, pulling base images, starting containers."
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
