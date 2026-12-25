#!/bin/sh
# Install the project's toolchain inside this folder only (.tools, .venv, node_modules).
# Nothing system-wide changes. Needs: python3 (any 3.x with venv) and internet access the first time.
# Downloads: uv, CPython 3.12, Python packages, Node.js 26 and npm packages, Playwright's Chromium
# (into the user's Playwright cache), plus the OCR model files that rapidocr ships inside its wheel.
set -eu
cd "$(dirname "$0")/../.."

UV_VERSION=0.14.0
NODE_VERSION=26.15.1

if [ ! -x .tools/bootstrap/bin/uv ]; then
  python3 -m venv .tools/bootstrap
  .tools/bootstrap/bin/pip install --quiet "uv==$UV_VERSION"
fi
UV_PYTHON_INSTALL_DIR="$PWD/.tools/python" .tools/bootstrap/bin/uv sync --all-extras --all-packages --group local-ai --frozen

if [ -x .tools/node/bin/node ]; then
  :
elif command -v node >/dev/null 2>&1 && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 22 ]; then
  echo "Using the system Node.js $(node --version)"
else
  .tools/bootstrap/bin/pip install --quiet nodeenv
  .tools/bootstrap/bin/nodeenv --prebuilt --node="$NODE_VERSION" .tools/node
fi
[ -d .tools/node/bin ] && PATH="$PWD/.tools/node/bin:$PATH"

(cd apps/textileflow/frontend && npm ci --no-audit --no-fund && npx playwright install chromium)
# The 67 MB embedding model and the 47 MB vision backbone, which the tests use. The 2.28 GB chat model is
# left to `make models`.
.venv/bin/python scripts/dev.py models --only embed
.venv/bin/python scripts/dev.py models --only vision
echo "Toolchain ready. Next: make setup"
