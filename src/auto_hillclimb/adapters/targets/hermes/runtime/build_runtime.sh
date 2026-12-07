#!/bin/sh
# Builds the Linux runtime the hermes agent runs on inside a task container: a relocatable
# Python and hermes's locked dependencies (not hermes itself: its source is copied into each
# task container from the variant that is being run). Run inside a throwaway builder
# container, with hermes's pyproject.toml and uv.lock readable under /lock and the runtime
# volume mounted at /opt/auto-hillclimb/runtime. No key is needed or read.
set -eu
RUNTIME=/opt/auto-hillclimb/runtime
if [ -e "$RUNTIME/READY" ]; then
    echo "runtime already built: $(cat "$RUNTIME/READY")"
    exit 0
fi
export UV_PYTHON_INSTALL_DIR="$RUNTIME/python"
export UV_LINK_MODE=copy
export UV_NO_CACHE=1
uv python install 3.14
[ -d "$RUNTIME/venv" ] || uv venv "$RUNTIME/venv" --python 3.14 --no-project
mkdir -p /tmp/lock && cp /lock/pyproject.toml /lock/uv.lock /tmp/lock/
cd /tmp/lock
uv export --frozen --no-emit-project --extra anthropic --no-hashes -o /tmp/requirements.txt
# Wheels only: a dependency compiled here would be tied to this container's C library.
uv pip install --no-deps --only-binary :all: -r /tmp/requirements.txt \
    --python "$RUNTIME/venv/bin/python"
"$RUNTIME/venv/bin/python" -c "import anthropic, openai, pydantic, ruamel.yaml"
echo "python $("$RUNTIME/venv/bin/python" -V | cut -d' ' -f2) $(uname -m) lock $(sha256sum /lock/uv.lock | cut -c1-16)" > "$RUNTIME/READY"
cat "$RUNTIME/READY"
