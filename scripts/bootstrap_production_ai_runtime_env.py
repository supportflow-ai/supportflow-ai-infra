#!/usr/bin/env python3
"""Create isolated Production AI env and persist the private profile token for Backend."""
import os
import secrets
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


def atomic_write(path: Path, content: str) -> None:
    if path.is_symlink():
        raise ValueError(f"Refusing to replace symlink env file: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def upsert_env(path: Path, updates: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                output.append(f"{key}={pending.pop(key)}")
                continue
        output.append(line)
    output.extend(f"{key}={value}" for key, value in pending.items())
    atomic_write(path, "\n".join(output) + "\n")


def bootstrap(source: Path, destination: Path, release_id: str, staging_source: Path) -> None:
    if not re.fullmatch(r"prd-[0-9]+-[0-9]+", release_id):
        raise ValueError("Invalid Production AI release identifier")
    if source.resolve() == destination.resolve():
        raise ValueError("Backend and AI runtime env files must be separate")
    source_values = read_env(source)
    token = source_values.get("AI_S2S_BEARER_TOKEN", "")
    staging_token = read_env(staging_source).get("AI_S2S_BEARER_TOKEN", "")
    if len(token) < 32 or any(ord(char) < 32 or ord(char) == 127 for char in token):
        raise ValueError("Backend Production AI S2S token is missing or invalid")
    if len(staging_token) < 32 or any(ord(char) < 32 or ord(char) == 127 for char in staging_token):
        raise ValueError("Backend Staging AI S2S token is missing or invalid")
    if secrets.compare_digest(token, staging_token):
        raise ValueError("Production and Staging AI S2S tokens must be different")

    # Reuse the profile credential across releases; rotate only when absent.
    profile_token = source_values.get("AI_PRODUCTION_PROFILE_TOKEN", "")
    if not profile_token:
        profile_token = secrets.token_urlsafe(48)
    if len(profile_token) < 32 or any(ord(char) < 33 or ord(char) == 127 for char in profile_token):
        raise ValueError("Production classifier-profile token is invalid")
    if secrets.compare_digest(profile_token, token) or secrets.compare_digest(profile_token, staging_token):
        raise ValueError("Production profile token must be distinct from environment S2S tokens")

    # Backend compose reads the same secret from .env.production; AI runtime
    # receives it through its isolated env file. Neither file is committed to Git.
    upsert_env(source, {"AI_PRODUCTION_PROFILE_TOKEN": profile_token})
    content = (
        f"AI_PRODUCTION_S2S_TOKEN={token}\n"
        f"AI_PRODUCTION_PROFILE_TOKEN={profile_token}\n"
        "AI_PRODUCTION_CLASSIFIER_PROVIDER=rule\n"
        "AI_PRODUCTION_PROFILE_CLASSIFIER_PROVIDER=ml\n"
        "AI_CLASSIFIER_MAX_CONCURRENCY=2\n"
        "AI_CLASSIFIER_MAX_QUEUE=16\n"
        "AI_CLASSIFIER_QUEUE_TIMEOUT_S=3\n"
        f"AI_EMBEDDING_CACHE_REVISION={release_id}\n"
    )
    atomic_write(destination, content)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit("usage: bootstrap_production_ai_runtime_env.py BACKEND_PRODUCTION_ENV OUTPUT_ENV RELEASE_ID BACKEND_STAGING_ENV")
    try:
        bootstrap(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    print("Production AI runtime and Backend profile credentials bootstrapped; secret value not displayed.")
