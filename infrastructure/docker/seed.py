"""Load the synthetic demo data into empty Compose databases: `docker compose run --rm seed`.

The same steps as `make setup` on the local path (scripts/dev.py `seed`), without the developer tooling.
Does nothing if TextileFlow already holds orders, so it never overwrites data.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import text


def main() -> None:
    from textileflow.db import get_engine

    engine = get_engine()
    with engine.connect() as c:
        if c.execute(text("SELECT count(*) FROM sales_order")).scalar():
            print("TextileFlow already holds orders; nothing loaded.")
            return
    size = os.environ.get("GARMENTOS_DEMO_SIZE", "medium")
    if size not in ("small", "medium", "large"):
        sys.exit(f"GARMENTOS_DEMO_SIZE must be small, medium or large, not {size!r}")
    with tempfile.TemporaryDirectory() as tmp:
        # The generator is our own module, started with a size checked above; no argument comes from a user.
        subprocess.run(  # noqa: S603
            [sys.executable, "-m", "garmentos_demo_data.cli", "--size", size, "--out", tmp], check=True
        )
        from textileflow.ai import embeddings
        from textileflow.seed import create_demo_users, load_dataset, load_knowledge

        counts = load_dataset(engine, Path(tmp) / "textileflow")
        emails = create_demo_users(engine, os.environ["DEMO_PASSWORD"])
        if embeddings.available():
            load_knowledge(engine, Path(tmp) / "knowledge")
        else:
            print("Document search is off: mount the embedding model at TEXTILEFLOW_EMBED_MODEL_DIR.")
    from factorytrack.db import get_engine as ft_engine
    from factorytrack.seed import load as ft_load
    from visionqc.db import get_engine as vqc_engine
    from visionqc.seed import load as vqc_load

    vqc_load(vqc_engine())
    ft_load(ft_engine())
    print(f"Loaded {sum(counts.values()):,} rows. Demo accounts: " + ", ".join(emails))


if __name__ == "__main__":
    main()
