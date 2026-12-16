#!/usr/bin/env python3
"""Validate the repository's protected-branch promotion direction."""

from __future__ import annotations

import argparse


PROTECTED_BRANCHES = {"dev", "staging", "main", "master"}


def validate_promotion(base: str, head: str) -> None:
    if not base or not head:
        raise ValueError("Pull request base and head branches are required.")

    if base == "dev":
        if head in PROTECTED_BRANCHES or head.startswith("release/"):
            raise ValueError(
                f"PR into dev must come from a working branch, not {head!r}."
            )
        return

    expected_head = {"staging": "dev", "main": "staging"}.get(base)
    if expected_head is None:
        raise ValueError(f"Unsupported PR target branch: {base!r}.")

    if head != expected_head:
        raise ValueError(
            f"PR into {base} must come from {expected_head}, not {head!r}."
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()

    try:
        validate_promotion(args.base, args.head)
    except ValueError as exc:
        parser.error(str(exc))

    print(f"Branch promotion direction: {args.head} -> {args.base}: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
