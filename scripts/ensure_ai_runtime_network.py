#!/usr/bin/env python3
"""Atomically pin a Backend environment to its own AI runtime network."""
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

TARGETS = {"staging", "production"}


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in TARGETS:
        raise SystemExit("Usage: ensure_ai_runtime_network.py <env-file> <staging|production>")
    path = Path(sys.argv[1])
    target = sys.argv[2]
    if not path.is_file():
        raise SystemExit("Backend environment file is missing")
    expected = f"supportflow-{target}-ai-network"
    original = path.read_text(encoding="utf-8")
    lines = original.splitlines()
    output = []
    inserted = False
    pattern = re.compile(r"^\s*AI_RUNTIME_NETWORK_NAME\s*=")
    for line in lines:
        if pattern.match(line):
            if not inserted:
                output.append(f"AI_RUNTIME_NETWORK_NAME={expected}")
                inserted = True
            continue
        output.append(line)
    if not inserted:
        if output and output[-1] != "":
            output.append("")
        output.append(f"AI_RUNTIME_NETWORK_NAME={expected}")
    updated = "\n".join(output) + "\n"
    if updated == original:
        print(f"Backend AI network already pinned to {expected}")
        return
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print(f"Backend environment pinned to {expected}; no other values were changed.")


if __name__ == "__main__":
    main()
