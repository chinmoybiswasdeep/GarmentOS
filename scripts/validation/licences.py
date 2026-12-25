"""Licences of everything installed for GarmentOS, and a CycloneDX software bill of materials.

Run: .venv/bin/python scripts/validation/licences.py
Writes docs/validation/LICENCES.md and docs/validation/sbom.cdx.json from what is installed: the Python
environment (.venv), the MQTT broker's environment (.tools/mqtt, if set up), the web app's lockfile, and the
models `make models` downloads. Licences are as each package declares them in its metadata; nobody has read
the licence texts, and a package that declares nothing is listed as unknown. No advisory database is queried:
that would send the dependency list off this machine.
"""

from __future__ import annotations

import json
import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_MD = ROOT / "docs/validation/LICENCES.md"
OUT_SBOM = ROOT / "docs/validation/sbom.cdx.json"
LOCK = ROOT / "apps/textileflow/frontend/package-lock.json"
OURS = {
    "garmentos-contracts",
    "garmentos-integration",
    "garmentos-demo-data",
    "textileflow",
    "factorytrack",
    "visionqc",
}
# Licences that set conditions on redistribution or linking worth a reviewer's attention.
WATCH = re.compile(r"\b(A?GPL|LGPL|EPL|MPL|CDDL|SSPL|EUPL|OSL|CC-BY-SA|Commons Clause)", re.I)
MODELS = [  # from scripts/dev.py MODELS, with the licence each model card states
    ("mlx-community/Qwen3-4B-Instruct-2507-4bit", "50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b", "Apache-2.0"),
    ("Qdrant/bge-small-en-v1.5-onnx-Q", "aa8f8b060edb00e03bfdd08813a2949946c8ba55", "MIT"),
    ("onnxmodelzoo/resnet18-v1-7", "e7cb849a949bdceba02356b8b923d53cc01108e1", "Apache-2.0"),
]
CLASSIFIER = {
    "MIT License": "MIT",
    "BSD License": "BSD",
    "Apache Software License": "Apache-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "Eclipse Public License 2.0 (EPL-2.0)": "EPL-2.0",
    "ISC License (ISCL)": "ISC",
    "The Unlicense (Unlicense)": "Unlicense",
}


def python_licence(d: metadata.Distribution) -> str:
    m = d.metadata
    expression = m.get("License-Expression")
    if expression:
        return expression.strip()
    classifiers = [c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
    named = [CLASSIFIER.get(c, c) for c in classifiers if c != "OSI Approved"]
    if named:
        return " OR ".join(dict.fromkeys(named))
    text = (m.get("License") or "").strip()
    if text and len(text) < 60 and "\n" not in text:
        return text
    return "unknown"


def python(where: str, path: list[str] | None = None) -> list[dict]:
    out = []
    for d in metadata.distributions(path=path) if path else metadata.distributions():
        name = d.metadata["Name"]
        if not name or name.lower() in OURS:
            continue
        out.append(
            {
                "ecosystem": "pypi",
                "where": where,
                "name": name,
                "version": d.version,
                "licence": python_licence(d),
            }
        )
    return sorted(
        {(c["name"].lower(), c["version"]): c for c in out}.values(), key=lambda c: c["name"].lower()
    )


def node() -> list[dict]:
    lock = json.loads(LOCK.read_text())
    out = []
    for key, p in lock["packages"].items():
        if not key:
            continue
        name = key.split("node_modules/")[-1]
        out.append(
            {
                "ecosystem": "npm",
                "where": "web app (development)" if p.get("dev") else "web app",
                "name": name,
                "version": p.get("version", "?"),
                "licence": p.get("license") or "unknown",
            }
        )
    return sorted(out, key=lambda c: c["name"])


def purl(c: dict) -> str:
    if c["ecosystem"] == "model":
        return f"pkg:huggingface/{c['name']}@{c['version']}"
    name = c["name"].replace("@", "%40") if c["ecosystem"] == "npm" else c["name"].lower()
    return f"pkg:{c['ecosystem']}/{name}@{c['version']}"


def main() -> int:
    components = python("Python services (.venv)")
    broker = sorted((ROOT / ".tools/mqtt/lib").glob("python*/site-packages"))
    if broker:
        components += python("MQTT broker (.tools/mqtt)", [str(broker[0])])
    components += node()
    components += [
        {
            "ecosystem": "model",
            "where": "models (make models)",
            "name": n,
            "version": rev[:12],
            "licence": lic,
        }
        for n, rev, lic in MODELS
    ]
    unknown = [c for c in components if c["licence"] == "unknown"]
    watch = [c for c in components if WATCH.search(c["licence"])]
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {"component": {"type": "application", "name": "garmentos", "version": "0.1.0"}},
        "components": [
            {
                "type": "machine-learning-model" if c["ecosystem"] == "model" else "library",
                "name": c["name"],
                "version": c["version"],
                "purl": purl(c),
                "licenses": [] if c["licence"] == "unknown" else [{"expression": c["licence"]}],
                "properties": [{"name": "garmentos:installed-in", "value": c["where"]}],
            }
            for c in components
        ],
    }
    OUT_SBOM.write_text(json.dumps(sbom, indent=1) + "\n")
    by_where: dict[str, int] = {}
    for c in components:
        by_where[c["where"]] = by_where.get(c["where"], 0) + 1
    lines = [
        "# Licences of installed components",
        "",
        "Generated by `scripts/validation/licences.py` from what is installed on this machine; the same list is in",
        "[sbom.cdx.json](sbom.cdx.json) (CycloneDX 1.5). Licences are as each package declares them; the texts",
        "were not read, and no advisory database was queried (that would send this list off the machine).",
        "",
        "| Installed in | Components |",
        "|---|---|",
        *[f"| {w} | {n} |" for w, n in by_where.items()],
        "",
        f"## Licences to review ({len(watch)})",
        "",
        "Licences with conditions on redistribution or modification. None is a problem for running the demo;",
        "each matters if GarmentOS is redistributed with the component inside it.",
        "",
        "| Component | Version | Licence | Installed in |",
        "|---|---|---|---|",
        *[f"| {c['name']} | {c['version']} | {c['licence']} | {c['where']} |" for c in watch],
        "",
        f"## No declared licence ({len(unknown)})",
        "",
        "| Component | Version | Installed in |",
        "|---|---|---|",
        *[f"| {c['name']} | {c['version']} | {c['where']} |" for c in unknown],
        "",
        "## All components",
        "",
        "| Component | Version | Licence | Installed in |",
        "|---|---|---|---|",
        *[f"| {c['name']} | {c['version']} | {c['licence']} | {c['where']} |" for c in components],
        "",
    ]
    OUT_MD.write_text("\n".join(lines))
    print(f"{len(components)} components; {len(watch)} to review; {len(unknown)} without a declared licence")
    print(f"Wrote {OUT_MD.relative_to(ROOT)} and {OUT_SBOM.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
