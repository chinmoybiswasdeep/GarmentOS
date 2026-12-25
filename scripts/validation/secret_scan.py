"""Look for credentials in the files Git tracks or would track, without printing them.

Run: .venv/bin/python scripts/validation/secret_scan.py [--history]   (exit 1 if a credential pattern is found)

--history also runs the credential patterns over every commit's added lines (`git log -p --all`).

Patterns: private keys, cloud and API tokens of common providers, and `password`/`secret`/`token` assignments
with a literal value. A literal value in a test or an example is listed for review, not counted, when it is in
ALLOWED below with the reason. This finds known shapes only: a credential in an unusual form, or one that was
committed and later removed (it stays in Git history), is not found. Values are masked in the output.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEFINITE = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),
}
ASSIGNED = re.compile(
    r"(?i)\b([a-z_]*(?:password|passwd|secret|token|api_key|apikey))\b\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']"
)
# Literal values that are not credentials, with why.
ALLOWED = {
    "test-event-secret": "the tests' event signing secret",
    "pw-for-other": "the password of the second factory in a test",
    "change-me-in-.env": "placeholder in an example",
    "test-device-secret": "the tests' FactoryTrack device secret",
    "not-the-secret": "a wrong secret a test sends on purpose",
}
SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".pdf",
    ".onnx",
    ".gz",
    ".zip",
    ".npz",
    ".pkl",
    ".bin",
    ".ico",
    ".woff2",
}


def files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return [ROOT / f for f in out if Path(f).suffix.lower() not in SKIP_SUFFIXES and (ROOT / f).is_file()]


def mask(value: str) -> str:
    return value[:3] + "…" + f"({len(value)} chars)"


def main() -> int:
    checked, definite, review = 0, [], []
    tracked_env = subprocess.run(
        ["git", "ls-files", ".env", "**/.env"], cwd=ROOT, capture_output=True, text=True
    ).stdout.split()
    for path in files():
        try:
            text = path.read_text(errors="strict")
        except (UnicodeDecodeError, OSError):
            continue
        checked += 1
        rel = path.relative_to(ROOT)
        for n, line in enumerate(text.splitlines(), 1):
            for kind, pattern in DEFINITE.items():
                if m := pattern.search(line):
                    definite.append(f"{rel}:{n}: {kind} {mask(m.group(0))}")
            for m in ASSIGNED.finditer(line):
                name, value = m.groups()
                if value in ALLOWED or value.startswith(("$", "{", "<", ":")) or "*" in value:
                    continue
                review.append(f"{rel}:{n}: {name} = {mask(value)}")
    print(f"Checked {checked} text files (tracked, or untracked and not ignored).")
    print(f".env tracked by Git: {'yes: ' + ', '.join(tracked_env) if tracked_env else 'no'}")
    print(f"Credential patterns found: {len(definite)}")
    for d in definite:
        print("  " + d)
    print(f"Literal values assigned to secret-like names, to review: {len(review)}")
    for r in review:
        print("  " + r)
    if "--history" in sys.argv:
        log = subprocess.run(
            ["git", "log", "-p", "--all", "--no-color", "--format=commit %h"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            errors="replace",
            check=True,
        ).stdout
        commit, found_in_history, commits = "", [], 0
        for line in log.splitlines():
            if line.startswith("commit "):
                commit, commits = line.split()[1], commits + 1
            elif line.startswith("+") and not line.startswith("+++"):
                for kind, pattern in DEFINITE.items():
                    if m := pattern.search(line):
                        found_in_history.append(f"{commit}: {kind} {mask(m.group(0))}")
        print(f"History: {commits} commits, credential patterns in added lines: {len(found_in_history)}")
        for h in found_in_history:
            print("  " + h)
        definite += found_in_history
    print(f"Allowed literals: {', '.join(f'{k} ({v})' for k, v in ALLOWED.items())}")
    return 1 if definite or tracked_env else 0


if __name__ == "__main__":
    sys.exit(main())
