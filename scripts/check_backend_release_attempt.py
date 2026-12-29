#!/usr/bin/env python3
"""Reject unsafe partial reruns before they request deployment credentials."""

import os

from backend_release_gate import require_backend_release_attempt


def main():
    try:
        run_id = int(os.environ.get("RUN_ID", ""))
        run_attempt = int(os.environ.get("RUN_ATTEMPT", ""))
    except ValueError:
        raise SystemExit("RUN_ID and RUN_ATTEMPT must be positive integers") from None
    try:
        release_id = require_backend_release_attempt(
            os.environ.get("RELEASE_ID", ""),
            os.environ.get("SOURCE_SHA", ""),
            run_id,
            run_attempt,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(f"Backend release ID matches workflow attempt {run_attempt}: {release_id}")


if __name__ == "__main__":
    main()
