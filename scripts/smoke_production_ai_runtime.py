#!/usr/bin/env python3
"""Runtime smoke for Production Rule/ML classifier profiles and real E5 embeddings."""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
import urllib.error
import urllib.request


BASE_URL = os.environ.get("PRODUCTION_AI_BASE_URL", "http://ai-service:8000").rstrip("/")
TOKEN = os.environ["AI_PRODUCTION_S2S_TOKEN"]
PROFILE_TOKEN = os.environ["AI_PRODUCTION_PROFILE_TOKEN"]


def request_json(path: str, payload: dict | None = None, *, token: str = TOKEN,
                 profile: str | None = None) -> dict:
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if profile is not None:
        headers["X-SupportFlow-Classifier"] = profile
    request = urllib.request.Request(
        BASE_URL + path,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="GET" if payload is None else "POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        if response.status != 200:
            raise RuntimeError(f"{path} returned HTTP {response.status}")
        return json.loads(response.read())


def expect_rejected(path: str, payload: dict, *, token: str | None,
                    profile: str | None = None, expected_status: int = 401) -> None:
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if profile is not None:
        headers["X-SupportFlow-Classifier"] = profile
    request = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raise RuntimeError(f"{path} accepted rejected request: HTTP {response.status}")
    except urllib.error.HTTPError as error:
        if error.code != expected_status:
            raise RuntimeError(f"{path} returned HTTP {error.code}; expected {expected_status}") from None


def wait_ready() -> None:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(BASE_URL + "/health/live", timeout=3) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.HTTPError):
            time.sleep(2)
    raise RuntimeError("Production AI liveness timeout")


def classification_payload() -> dict:
    return {
        "requestId": "00000000-0000-0000-0000-000000000001",
        "ticketId": "00000000-0000-0000-0000-000000000002",
        "ticketRevision": 1,
        "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
        "title": "Lỗi VPN",
        "description": "Cisco AnyConnect không kết nối",
    }


def assert_vpn_result(result: dict, payload: dict, profile: str) -> None:
    assert result["requestId"] == payload["requestId"], (profile, result)
    assert result["ticketId"] == payload["ticketId"], (profile, result)
    assert any(
        item.get("field") == "category" and item.get("value") == "VPN"
        for item in result["suggestions"]
    ), (profile, result)


def smoke_classifiers() -> None:
    payload = classification_payload()
    expect_rejected("/v1/ticket-classifications", payload, token=None)
    expect_rejected("/v1/ticket-classifications", payload, token="invalid-production-token")
    expect_rejected(
        "/v1/ticket-classifications", payload, token=PROFILE_TOKEN, profile="ml",
        expected_status=403,
    )

    # Backend Production token follows the same default-ML and explicit Rule/ML routing as Staging.
    default_result = request_json("/v1/ticket-classifications", payload, token=TOKEN)
    assert_vpn_result(default_result, payload, "backend-default-ml")
    print("classifier Backend default ML: PASS")

    for profile in ("rule", "ml"):
        result = request_json(
            "/v1/ticket-classifications", payload, token=TOKEN, profile=profile
        )
        assert_vpn_result(result, payload, profile)
        print(f"classifier Backend profile {profile}: PASS")

    # Private secondary Production caller remains pinned to Rule.
    production_result = request_json("/v1/ticket-classifications", payload, token=PROFILE_TOKEN)
    assert_vpn_result(production_result, payload, "production-default-rule")
    print("classifier secondary Production default Rule: PASS")


def smoke_embedding() -> None:
    title = "Production AI embedding smoke"
    content = ("Hướng dẫn xử lý kết nối VPN nội bộ. " * 100).strip()
    source = f"{len(title.encode('utf-8'))}:{title}{len(content.encode('utf-8'))}:{content}"
    payload = {
        "requestId": "00000000-0000-0000-0000-000000000011",
        "articleId": "00000000-0000-0000-0000-000000000012",
        "articleVersionId": "00000000-0000-0000-0000-000000000013",
        "versionNumber": 1,
        "profileId": "kb-e5-small-384-v1",
        "sourceHash": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "title": title,
        "content": content,
    }
    expect_rejected("/v1/knowledge-indexes:prepare", payload, token=None)
    first = request_json("/v1/knowledge-indexes:prepare", payload)
    second = request_json("/v1/knowledge-indexes:prepare", payload)
    assert first["sourceHash"] == payload["sourceHash"]
    assert first["profileId"] == payload["profileId"]
    assert first["chunks"], first
    assert len(first["chunks"]) == len(second["chunks"])
    for left, right in zip(first["chunks"], second["chunks"], strict=True):
        vector = left["embedding"]
        assert left["chunkId"] == right["chunkId"]
        assert len(vector) == 384 and all(math.isfinite(value) for value in vector)
        assert abs(sum(value * value for value in vector) - 1.0) < 0.002
        assert max(abs(a - b) for a, b in zip(vector, right["embedding"], strict=True)) < 1e-5
    print(f"embedding local-e5: PASS ({len(first['chunks'])} chunks, 384 dimensions)")


def main() -> None:
    wait_ready()
    ready = request_json("/health/ready")
    assert ready.get("status") == "ready", ready
    # Older runtimes expose one default classifier; current runtimes expose all available profiles.
    if "classifiers" in ready:
        classifiers = ready["classifiers"]
        assert isinstance(classifiers, list) and {"rule", "ml"}.issubset(set(classifiers)), ready
    else:
        assert ready.get("classifier") == "rule", ready
    embedding = request_json("/health/embedding")
    assert embedding == {"status": "ready"}, embedding
    smoke_classifiers()
    smoke_embedding()
    print("Production AI Runtime Rule/ML/E5 smoke: PASS")


if __name__ == "__main__":
    main()
