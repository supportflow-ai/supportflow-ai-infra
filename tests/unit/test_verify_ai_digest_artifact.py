import hashlib
import http.server
import io
import json
from pathlib import Path
import sys
import threading
import unittest
import urllib.error
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import verify_ai_digest_artifact as mod


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def make_metadata(sha: str, digest_hex: str, repo: str = "supportflow-ai/ai-service") -> bytes:
    return json.dumps({
        "repository": repo,
        "commit": sha,
        "images": {"ai-service": f"ghcr.io/supportflow-ai/ai-service@sha256:{digest_hex}"},
    }).encode("utf-8")


class FakeResponse:
    def __init__(self, body: bytes, final_url: str):
        self._body = body
        self._url = final_url
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            chunk = self._body[self._pos:]
            self._pos = len(self._body)
            return chunk
        chunk = self._body[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeOpener:
    def __init__(self, actions):
        self.actions = list(actions)
        self.requests = []

    def open(self, request, timeout=30):
        self.requests.append((request.full_url, dict(request.header_items())))
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


def make_redirect(code: int, location: str | None) -> urllib.error.HTTPError:
    headers = {}
    if location is not None:
        headers["Location"] = location
    return urllib.error.HTTPError(
        url="https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
        code=code,
        msg="Found",
        hdrs=headers,
        fp=io.BytesIO(b""),
    )


class VerifyAiDigestArtifactTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.digest_hex = "b" * 64
        self.run_id = "987654"
        self.token = "synthetic-test-value-" + "x" * 24
        self.headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        self.archive = make_zip({"ai-service.json": make_metadata(self.sha, self.digest_hex)})
        self.archive_hash = hashlib.sha256(self.archive).hexdigest()

    def test_happy_path_strips_auth_on_blob_redirect(self):
        storage_url = "https://productionresultssa0.blob.core.windows.net/actions/artifact.zip?sig=fake"
        api_opener = FakeOpener([make_redirect(302, storage_url)])
        storage_opener = FakeOpener([FakeResponse(self.archive, storage_url)])

        payload = mod.download_actions_artifact(
            "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/42/zip",
            self.headers,
            api_opener=api_opener,
            storage_opener=storage_opener,
        )
        self.assertEqual(payload, self.archive)
        self.assertIn("Authorization", api_opener.requests[0][1])
        storage_headers = {k.lower() for k in storage_opener.requests[0][1]}
        self.assertNotIn("authorization", storage_headers)
        self.assertNotIn("x-github-api-version", storage_headers)

        image = mod.extract_verified_ai_image(payload, self.sha, expected_digest=f"sha256:{self.archive_hash}")
        self.assertEqual(image, f"ghcr.io/supportflow-ai/ai-service@sha256:{self.digest_hex}")

    def test_accepts_githubusercontent_redirect_and_resolve_flow(self):
        storage_url = "https://objects.githubusercontent.com/github-production-release-asset/123"
        artifact = {
            "id": 77,
            "name": f"ghcr-ai-service-{self.sha}",
            "expired": False,
            "digest": f"sha256:{self.archive_hash}",
            "workflow_run": {"id": int(self.run_id)},
        }
        api_opener = FakeOpener([make_redirect(302, storage_url)])
        storage_opener = FakeOpener([FakeResponse(self.archive, storage_url)])

        image = mod.resolve_ai_image_from_ci(
            self.sha,
            self.run_id,
            self.token,
            fetch_json=lambda url, hdrs: {"total_count": 1, "artifacts": [artifact]},
            api_opener=api_opener,
            storage_opener=storage_opener,
        )
        self.assertEqual(image, f"ghcr.io/supportflow-ai/ai-service@sha256:{self.digest_hex}")
        storage_headers = {k.lower() for k in storage_opener.requests[0][1]}
        self.assertNotIn("authorization", storage_headers)

    def test_rejects_untrusted_redirect_urls(self):
        bad_urls = [
            "http://objects.githubusercontent.com/artifact.zip",
            "https://evil.example.com/artifact.zip",
            "https://fakeblob.core.windows.net/artifact.zip",
            "https://blob.core.windows.net/artifact.zip",
            "https://githubusercontent.com/artifact.zip",
            "https://user:pass@productionresultssa0.blob.core.windows.net/artifact.zip",
            "https://token@objects.githubusercontent.com/artifact.zip",
            "https://productionresultssa0.blob.core.windows.net:8443/artifact.zip",
            "https://objects.githubusercontent.com:80/artifact.zip",
            "https://evil.blob.core.windows.net.attacker.com/artifact.zip",
            "https://objects.githubusercontent.com.attacker.com/artifact.zip",
            "https://productionresultssa0.blob.core.windows.net./artifact.zip",
            "https://127.0.0.1/artifact.zip",
            "https://[::1]/artifact.zip",
            "https://169.254.169.254/latest/meta-data/",
        ]
        for bad_url in bad_urls:
            with self.subTest(bad_url=bad_url):
                api_opener = FakeOpener([make_redirect(302, bad_url)])
                storage_opener = FakeOpener([])
                with self.assertRaises(ValueError):
                    mod.download_actions_artifact(
                        "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                        self.headers,
                        api_opener=api_opener,
                        storage_opener=storage_opener,
                    )
                self.assertEqual(storage_opener.requests, [])

    def test_rejects_storage_redirect_chain_leaving_allowlist_for_all_codes(self):
        hop1 = "https://objects.githubusercontent.com/hop1"
        evil_hop2 = "https://attacker.invalid/hop2"
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                api_opener = FakeOpener([make_redirect(code, hop1)])
                storage_opener = FakeOpener([make_redirect(code, evil_hop2)])
                with self.assertRaises(ValueError):
                    mod.download_actions_artifact(
                        "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                        self.headers,
                        api_opener=api_opener,
                        storage_opener=storage_opener,
                    )
                self.assertEqual(len(storage_opener.requests), 1)
                self.assertEqual(storage_opener.requests[0][0], hop1)
                self.assertNotIn("authorization", {k.lower() for k in storage_opener.requests[0][1]})

    def test_follows_multi_hop_trusted_storage_redirects_without_auth(self):
        hop1 = "https://objects.githubusercontent.com/hop1"
        hop2 = "https://productionresultssa0.blob.core.windows.net:443/hop2?sig=fake"
        api_opener = FakeOpener([make_redirect(302, hop1)])
        storage_opener = FakeOpener([
            make_redirect(307, hop2),
            FakeResponse(self.archive, hop2),
        ])
        payload = mod.download_actions_artifact(
            "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
            self.headers,
            api_opener=api_opener,
            storage_opener=storage_opener,
        )
        self.assertEqual(payload, self.archive)
        self.assertEqual(len(storage_opener.requests), 2)
        for _, req_headers in storage_opener.requests:
            self.assertNotIn("authorization", {k.lower() for k in req_headers})

    def test_rejects_excessive_storage_redirect_hops(self):
        hop = "https://objects.githubusercontent.com/loop"
        api_opener = FakeOpener([make_redirect(302, hop)])
        storage_opener = FakeOpener([make_redirect(302, hop) for _ in range(5)])
        with self.assertRaises(ValueError):
            mod.download_actions_artifact(
                "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                self.headers,
                api_opener=api_opener,
                storage_opener=storage_opener,
            )

    def test_fetch_json_refuses_cross_host_redirect_and_never_forwards_auth(self):
        received_target_auth = []

        class TargetHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                received_target_auth.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"artifacts":[]}')

            def log_message(self, format, *args):
                return

        target_server = http.server.HTTPServer(("127.0.0.1", 0), TargetHandler)
        target_port = target_server.server_address[1]
        target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
        target_thread.start()

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{target_port}/leak")
                self.end_headers()

            def log_message(self, format, *args):
                return

        redirect_server = http.server.HTTPServer(("localhost", 0), RedirectHandler)
        redirect_port = redirect_server.server_address[1]
        redirect_thread = threading.Thread(target=redirect_server.serve_forever, daemon=True)
        redirect_thread.start()

        try:
            with self.assertRaises(ValueError):
                mod._fetch_json_no_redirect(
                    f"http://localhost:{redirect_port}/api",
                    {"Authorization": "Bearer " + self.token},
                    validate_api_url=False,
                )
            self.assertEqual(received_target_auth, [])
            with self.assertRaises(ValueError):
                mod._default_fetch_json(
                    f"http://localhost:{redirect_port}/api",
                    {"Authorization": "Bearer " + self.token},
                )
        finally:
            redirect_server.shutdown()
            redirect_server.server_close()
            target_server.shutdown()
            target_server.server_close()

    def test_supports_backend_ci_artifact_contract_and_rejects_unlisted_source(self):
        repo = "supportflow-ai/ai-it-service-desk"
        image_name = "servicedesk-api"
        metadata = json.dumps({
            "repository": repo,
            "commit": self.sha,
            "images": {image_name: f"ghcr.io/supportflow-ai/{image_name}@sha256:{self.digest_hex}"},
        }).encode("utf-8")
        archive = make_zip({f"{image_name}.json": metadata})
        archive_hash = hashlib.sha256(archive).hexdigest()
        storage_url = "https://objects.githubusercontent.com/backend-artifact"
        artifact = {
            "id": 99,
            "name": f"ghcr-{image_name}-{self.sha}",
            "expired": False,
            "digest": f"sha256:{archive_hash}",
            "workflow_run": {"id": int(self.run_id)},
        }
        resolved = mod.resolve_ghcr_image_from_ci(
            self.sha,
            self.run_id,
            self.token,
            repository=repo,
            image_name=image_name,
            fetch_json=lambda url, hdrs: {"total_count": 1, "artifacts": [artifact]},
            api_opener=FakeOpener([make_redirect(302, storage_url)]),
            storage_opener=FakeOpener([FakeResponse(archive, storage_url)]),
        )
        self.assertEqual(resolved, f"ghcr.io/supportflow-ai/{image_name}@sha256:{self.digest_hex}")

        with self.assertRaises(ValueError):
            mod.resolve_ghcr_image_from_ci(
                self.sha,
                self.run_id,
                self.token,
                repository="attacker/repo",
                image_name=image_name,
            )

    def test_pagination_fails_closed_when_incomplete_and_passes_when_complete(self):
        name = f"ghcr-ai-service-{self.sha}"
        base_url = "https://api.github.com/repos/supportflow-ai/ai-service"
        run_id_int = int(self.run_id)
        match = {"id": 1, "name": name, "expired": False, "workflow_run": {"id": run_id_int}}

        # total_count=1001, page 1 has 1 match + 98 others, pages 2..10 each have 99 others (seen=990 < 1001).
        pages_1001 = [
            {"total_count": 1001, "artifacts": [match, *[{"id": 10 + i, "name": f"o-{i}", "expired": False} for i in range(98)]]},
            *[
                {"total_count": 1001, "artifacts": [{"id": p * 100 + i, "name": f"p{p}-{i}", "expired": False} for i in range(99)]}
                for p in range(2, 11)
            ],
        ]
        it = iter(pages_1001)
        with self.assertRaisesRegex(ValueError, "MAX_PAGES"):
            mod.find_digest_artifact(base_url, self.run_id, self.sha, self.headers, fetch_json=lambda u, h: next(it))

        # Missing total_count with 10 full pages of 100 artifacts must fail closed.
        pages_full_no_total = [
            {"artifacts": [match, *[{"id": 10 + i, "name": f"o-{i}", "expired": False} for i in range(99)]]},
            *[
                {"artifacts": [{"id": p * 1000 + i, "name": f"q{p}-{i}", "expired": False} for i in range(100)]}
                for p in range(2, 11)
            ],
        ]
        it2 = iter(pages_full_no_total)
        with self.assertRaisesRegex(ValueError, "MAX_PAGES"):
            mod.find_digest_artifact(base_url, self.run_id, self.sha, self.headers, fetch_json=lambda u, h: next(it2))

        # Early empty page while seen_count < total_count must fail closed.
        pages_early_empty = [
            {"total_count": 1001, "artifacts": [match]},
            {"total_count": 1001, "artifacts": []},
        ]
        it3 = iter(pages_early_empty)
        with self.assertRaisesRegex(ValueError, "ended early"):
            mod.find_digest_artifact(base_url, self.run_id, self.sha, self.headers, fetch_json=lambda u, h: next(it3))

        # Valid multi-page pagination finishing with seen_count == total_count (< 1000).
        pages_ok = [
            {"total_count": 101, "artifacts": [{"id": 1000 + i, "name": f"x-{i}", "expired": False} for i in range(100)]},
            {"total_count": 101, "artifacts": [match]},
        ]
        it4 = iter(pages_ok)
        found = mod.find_digest_artifact(base_url, self.run_id, self.sha, self.headers, fetch_json=lambda u, h: next(it4))
        self.assertEqual(found["id"], 1)

    def test_rejects_missing_location_header_on_redirect(self):
        api_opener = FakeOpener([make_redirect(302, None)])
        with self.assertRaises(ValueError):
            mod.download_actions_artifact(
                "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                self.headers,
                api_opener=api_opener,
                storage_opener=FakeOpener([]),
            )

    def test_rejects_final_url_redirect_to_untrusted_host(self):
        storage_url = "https://objects.githubusercontent.com/start"
        api_opener = FakeOpener([make_redirect(302, storage_url)])
        storage_opener = FakeOpener([FakeResponse(self.archive, "https://attacker.invalid/payload")])
        with self.assertRaises(ValueError):
            mod.download_actions_artifact(
                "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                self.headers,
                api_opener=api_opener,
                storage_opener=storage_opener,
            )

    def test_rejects_expired_missing_duplicate_and_wrong_run_artifacts(self):
        name = f"ghcr-ai-service-{self.sha}"
        cases = {
            "none": [{"total_count": 0, "artifacts": []}],
            "expired": [{"total_count": 1, "artifacts": [{"id": 1, "name": name, "expired": True, "workflow_run": {"id": int(self.run_id)}}]}],
            "duplicate_same_page": [{"total_count": 2, "artifacts": [
                {"id": 1, "name": name, "expired": False, "workflow_run": {"id": int(self.run_id)}},
                {"id": 2, "name": name, "expired": False, "workflow_run": {"id": int(self.run_id)}},
            ]}],
            "duplicate_across_pages": [
                {"total_count": 101, "artifacts": [
                    {"id": 1, "name": name, "expired": False, "workflow_run": {"id": int(self.run_id)}},
                    *[{"id": 100 + i, "name": f"other-{i}", "expired": False} for i in range(99)],
                ]},
                {"total_count": 101, "artifacts": [{"id": 2, "name": name, "expired": False, "workflow_run": {"id": int(self.run_id)}}]},
            ],
            "wrong_run": [{"total_count": 1, "artifacts": [{"id": 1, "name": name, "expired": False, "workflow_run": {"id": 111}}]}],
        }
        for label, pages in cases.items():
            with self.subTest(case=label):
                it = iter(pages)
                with self.assertRaises(ValueError):
                    mod.find_digest_artifact(
                        "https://api.github.com/repos/supportflow-ai/ai-service",
                        self.run_id,
                        self.sha,
                        self.headers,
                        fetch_json=lambda url, hdrs, _it=it: next(_it),
                    )

    def test_rejects_archive_digest_mismatch_and_metadata_tampering(self):
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(self.archive, self.sha, expected_digest="sha256:" + "0" * 64)

        wrong_repo = make_zip({"ai-service.json": make_metadata(self.sha, self.digest_hex, repo="evil/repo")})
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(wrong_repo, self.sha)

        wrong_sha = make_zip({"ai-service.json": make_metadata("c" * 40, self.digest_hex)})
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(wrong_sha, self.sha)

        mutable_tag = make_zip({"ai-service.json": json.dumps({
            "repository": "supportflow-ai/ai-service",
            "commit": self.sha,
            "images": {"ai-service": "ghcr.io/supportflow-ai/ai-service:staging"},
        }).encode("utf-8")})
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(mutable_tag, self.sha)

    def test_rejects_duplicate_json_and_zip_limits(self):
        dup = make_zip({
            "ai-service.json": make_metadata(self.sha, self.digest_hex),
            "sub/ai-service.json": make_metadata(self.sha, self.digest_hex),
        })
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(dup, self.sha)

        too_many = make_zip({f"extra-{i}.txt": b"x" for i in range(mod.MAX_ARCHIVE_ENTRIES + 1)})
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(too_many, self.sha)

        oversized_member = make_zip({"ai-service.json": b"x" * (mod.MAX_MEMBER_BYTES + 1)})
        with self.assertRaises(ValueError):
            mod.extract_verified_ai_image(oversized_member, self.sha)

        storage_url = "https://objects.githubusercontent.com/big"
        api_opener = FakeOpener([make_redirect(302, storage_url)])
        storage_opener = FakeOpener([FakeResponse(b"z" * (mod.MAX_ARCHIVE_BYTES + 1), storage_url)])
        with self.assertRaises(ValueError):
            mod.download_actions_artifact(
                "https://api.github.com/repos/supportflow-ai/ai-service/actions/artifacts/1/zip",
                self.headers,
                api_opener=api_opener,
                storage_opener=storage_opener,
            )


if __name__ == "__main__":
    unittest.main()
