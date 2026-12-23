#!/usr/bin/env python3
"""Create the isolated Staging AI env from the existing Backend Staging secret."""
import os
from pathlib import Path
import re
import sys
import tempfile


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def bootstrap(source: Path, destination: Path, release_id: str) -> None:
    if not re.fullmatch(r"stg-[0-9]+-[0-9]+", release_id):
        raise ValueError("Invalid Staging AI release identifier")
    token = read_env(source).get("AI_S2S_BEARER_TOKEN", "")
    if len(token) < 32 or any(ord(char) < 32 or ord(char) == 127 for char in token):
        raise ValueError("Backend Staging AI S2S token is missing or invalid")
    content = (
        f"AI_STAGING_S2S_TOKEN={token}\n"
        "AI_STAGING_CLASSIFIER_PROVIDER=ml\n"
        "AI_CLASSIFIER_MAX_CONCURRENCY=2\n"
        "AI_CLASSIFIER_MAX_QUEUE=16\n"
        "AI_CLASSIFIER_QUEUE_TIMEOUT_S=3\n"
        f"AI_EMBEDDING_CACHE_REVISION={release_id}\n"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".env.staging-ai-runtime.", dir=destination.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        os.chmod(destination, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("usage: bootstrap_staging_ai_runtime_env.py BACKEND_ENV OUTPUT_ENV RELEASE_ID")
    try:
        bootstrap(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    print("Staging AI runtime environment bootstrapped; secret value not displayed.")
