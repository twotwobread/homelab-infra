"""Consume one local dry-run request. No remote or execution backend."""
import json
import os
from pathlib import Path
import stat
import sys
import uuid

OPERATIONS = {"access-check", "package-pg16-review", "database-pg16-r2-review"}
FIXED = {
    "project": "homelab-infra",
    "target": "minipc-host",
    "approval": "local-dry-run",
    "authentication": "simulated",
}


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def consume():
    if len(sys.argv) != 1:
        raise ValueError
    data = sys.stdin.buffer.read(2049)
    if len(data) > 2048:
        raise ValueError
    request = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(request, dict) or request.keys() != FIXED.keys() | {"operation", "id"}:
        raise ValueError
    if any(request[k] != value for k, value in FIXED.items()):
        raise ValueError
    if request["operation"] not in OPERATIONS:
        raise ValueError
    identifier = request["id"]
    if not isinstance(identifier, str):
        raise ValueError
    parsed = uuid.UUID(identifier)
    if str(parsed) != identifier or parsed.version != 4:
        raise ValueError

    state = Path.home() / ".homelab-infra-preflight"
    state.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(state, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError
        marker = os.open(identifier, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
        os.close(marker)
        os.fsync(directory)
    finally:
        os.close(directory)


if __name__ == "__main__":
    try:
        consume()
    except (ValueError, TypeError, OSError, RecursionError):
        sys.exit("Local preflight refused.")
    print("Local dry run accepted. Operator review required.")
