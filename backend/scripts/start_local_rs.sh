#!/usr/bin/env bash
# Starts Pyrex's local single-node MongoDB replica set (rs0) on 127.0.0.1:27018
# using portable workspace-relative paths and idempotently initiates rs0.
set -euo pipefail

PORT="${1:-27018}"
REPL_SET="${2:-rs0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DATA_DIR="${BACKEND_DIR}/.mongodb-rs0"
LOG_PATH="${DATA_DIR}/mongod.log"
CONFIG_PATH="${BACKEND_DIR}/mongod.rs0.conf"

PYTHON_EXE="${BACKEND_DIR}/.venv/bin/python"
if [ ! -x "${PYTHON_EXE}" ]; then
  PYTHON_EXE="python3"
fi

mkdir -p "${DATA_DIR}"

if ! command -v mongod >/dev/null 2>&1; then
  echo "mongod not found on PATH. Install MongoDB Community Server first." >&2
  exit 1
fi

if ! "${PYTHON_EXE}" -c "import socket; s=socket.create_connection(('127.0.0.1', ${PORT}), 1); s.close()" 2>/dev/null; then
  echo "Starting local MongoDB replica set '${REPL_SET}' on 127.0.0.1:${PORT}..."
  mongod \
    --config "${CONFIG_PATH}" \
    --dbpath "${DATA_DIR}" \
    --logpath "${LOG_PATH}" \
    --logappend \
    --port "${PORT}" \
    --replSet "${REPL_SET}" \
    --fork
else
  echo "MongoDB is already listening on 127.0.0.1:${PORT}."
fi

"${PYTHON_EXE}" - <<EOF
import sys, time
from pymongo import MongoClient
from pymongo.errors import OperationFailure

client = MongoClient("mongodb://127.0.0.1:${PORT}/?directConnection=true", serverSelectionTimeoutMS=10000)
try:
    status = client.admin.command("replSetGetStatus")
    print(f"Replica set already initialized: {status.get('set')} (myState={status.get('myState')})")
except OperationFailure:
    print("Initiating single-node replica set '${REPL_SET}'...")
    client.admin.command(
        "replSetInitiate",
        {"_id": "${REPL_SET}", "members": [{"_id": 0, "host": "127.0.0.1:${PORT}"}]},
    )

deadline = time.time() + 30
while time.time() < deadline:
    hello = client.admin.command("hello")
    if hello.get("isWritablePrimary") and hello.get("setName") == "${REPL_SET}":
        print(f"Replica set '${REPL_SET}' is PRIMARY and ready for ACID transactions on 127.0.0.1:${PORT}.")
        sys.exit(0)
    time.sleep(0.5)

print("Timed out waiting for replica set PRIMARY.", file=sys.stderr)
sys.exit(1)
EOF
