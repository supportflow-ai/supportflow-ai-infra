import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_production_backend_readonly as audit  # noqa: E402


DIGEST_API = "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "a" * 64
DIGEST_WORKER = "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "b" * 64
DIGEST_DB = "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "c" * 64
DIGEST_AI = "ghcr.io/supportflow-ai/ai-service@sha256:" + "d" * 64
DIGEST_PG = "pgvector/pgvector:0.8.1-pg17-bookworm@sha256:" + "e" * 64
DIGEST_NGINX = "nginx:stable-alpine3.24@sha256:" + "f" * 64
DIGEST_CLAM = "clamav/clamav@sha256:" + "1" * 64
IMAGE_ID = "sha256:" + "2" * 64
CREATED = "2026-12-20T10:00:00Z"
SECRET_SENTINEL = "SUPER_SECRET_PASSWORD_XYZ"
DSN_SENTINEL = "Host=10.0.0.99;Port=5432;Database=prod;Username=app;Password=SUPER_SECRET_PASSWORD_XYZ"
FAKE_IP_1 = "172.29.240.3"
FAKE_IP_2 = "172.29.240.4"


class Completed:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _inspect_line(state="running", health="healthy", oom="false", exit_code="0", restarts="0",
                  image=DIGEST_API, networks="supportflow-production-ingress,supportflow-production-network,",
                  volumes=""):
    return (
        f"{state}|{health}|{oom}|{exit_code}|{restarts}|"
        f"{CREATED}|{CREATED}|{IMAGE_ID}|{image}|{networks}|{volumes}"
    )


def _make_state_dir(tmp: Path, *, with_env=True, with_current=True, with_prev=True, with_pending=False):
    if with_env:
        env_dir = tmp / "deploy"
        env_dir.mkdir(parents=True, exist_ok=True)
        (env_dir / ".env.production").write_text(
            f"APP_DATABASE_CONNECTION_STRING={DSN_SENTINEL}\nJWT_SECRET_KEY={SECRET_SENTINEL}\n",
            encoding="utf-8",
        )
        (env_dir / "compose.release.yml").write_text("services: {}\n", encoding="utf-8")
    state_dir = tmp / ".deploy-state/production"
    state_dir.mkdir(parents=True, exist_ok=True)
    if with_current:
        (state_dir / "current-images.env").write_text(
            f"API_IMAGE={DIGEST_API}\nWORKER_IMAGE={DIGEST_WORKER}\nDATABASE_IMAGE={DIGEST_DB}\nEXTRA_SECRET={SECRET_SENTINEL}\n",
            encoding="utf-8",
        )
    if with_prev:
        (state_dir / "previous-images.env").write_text(
            f"API_IMAGE={DIGEST_API}\nWORKER_IMAGE={DIGEST_WORKER}\nDATABASE_IMAGE={DIGEST_DB}\n",
            encoding="utf-8",
        )
    if with_pending:
        rel = state_dir / "releases/be-pending-1"
        rel.mkdir(parents=True, exist_ok=True)
        (rel / "images.env").write_text(
            f"API_IMAGE={DIGEST_API}\nWORKER_IMAGE={DIGEST_WORKER}\nDATABASE_IMAGE={DIGEST_DB}\n",
            encoding="utf-8",
        )
        import os
        future = 1900000000.0
        os.utime(rel / "images.env", (future, future))


class ProductionBackendAuditTests(unittest.TestCase):
    def test_workflow_guardrails_and_no_raw_output(self):
        wf = (ROOT / ".github/workflows/production-backend-audit.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("\n  push:", wf)
        self.assertNotIn("\n  pull_request:", wf)
        self.assertNotIn("\n  schedule:", wf)
        self.assertIn("if: github.ref == 'refs/heads/main'", wf)
        self.assertIn('[[ "$GITHUB_REF" == "refs/heads/main" ]]', wf)
        self.assertIn("contents: read", wf)
        self.assertIn("id-token: write", wf)
        self.assertNotIn("packages:", wf)
        self.assertNotIn("StandardErrorContent", wf)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", wf)
        self.assertIn("aws-actions/configure-aws-credentials@7474bc4690e29a8392af63c5b98e7449536d5c3a", wf)
        self.assertIn("is_valid_audit_output", wf)
        self.assertIn("build_ssm_audit_parameters", wf)
        self.assertIn("classify_ssm_send_error", wf)
        self.assertIn("describe-instance-information", wf)
        self.assertNotIn("environment: production", wf)
        self.assertNotIn("docker logs", wf)
        self.assertNotIn("ss -lntup", wf)
        self.assertNotIn("ip -brief", wf)

    def test_ssm_payload_compression_integrity_and_size_limit(self):
        raw = (ROOT / "scripts/audit_production_backend_readonly.py").read_bytes()
        payload_json, metrics = audit.build_ssm_audit_parameters(raw)
        self.assertLess(metrics["parameters_json_bytes"], audit.MAX_SSM_PARAMETERS_BYTES)
        self.assertLess(metrics["parameters_json_bytes"], 20000)

        parsed = json.loads(payload_json)
        self.assertEqual(list(parsed.keys()), ["commands"])
        cmd = parsed["commands"][0]
        m = re.search(r'b64decode\("([A-Za-z0-9+/=]+)"\)', cmd)
        self.assertIsNotNone(m)
        decompressed = zlib.decompress(base64.b64decode(m.group(1)))
        self.assertEqual(decompressed, raw)
        expected_sha = hashlib.sha256(raw).hexdigest()
        self.assertIn(expected_sha, cmd)

        with self.assertRaises(ValueError):
            audit.build_ssm_audit_parameters(raw, max_parameters_bytes=100)

    def test_classify_ssm_send_error_never_returns_raw_text(self):
        self.assertEqual(
            audit.classify_ssm_send_error(f"MaxDocumentSizeExceeded {SECRET_SENTINEL} {FAKE_IP_1}"),
            "max_document_size_exceeded",
        )
        self.assertEqual(
            audit.classify_ssm_send_error(f"AccessDeniedException {DSN_SENTINEL}"),
            "access_denied",
        )
        self.assertEqual(
            audit.classify_ssm_send_error(f"Completely unknown {SECRET_SENTINEL}"),
            "unknown_send_error",
        )

    def test_ssm_invocation_lookup_retryable(self):
        self.assertTrue(audit.ssm_invocation_lookup_retryable("InvocationDoesNotExist: retry"))
        self.assertFalse(audit.ssm_invocation_lookup_retryable("AccessDenied"))

    def test_full_ready_audit_with_no_ip_or_secret_leaks(self):
        def runner(argv, **_kwargs):
            if argv[:3] == ["docker", "inspect", "--format"]:
                fmt, target = argv[3], argv[4]
                if "Aliases" in fmt:
                    return Completed(0, "production-api,\n")
                if ".IPAddress" in fmt:
                    return Completed(0, (FAKE_IP_1 if "api-1" in target else FAKE_IP_2) + "\n")
                if target == "supportflow-production-api-1-1":
                    return Completed(0, _inspect_line(image=DIGEST_API))
                if target == "supportflow-production-api-2-1":
                    return Completed(0, _inspect_line(image=DIGEST_API))
                if target == "supportflow-production-worker-1":
                    return Completed(0, _inspect_line(health="none", image=DIGEST_WORKER, networks="supportflow-production-network,"))
                if target == "supportflow-production-postgres-1":
                    return Completed(0, _inspect_line(image=DIGEST_PG, networks="supportflow-production-network,", volumes="supportflow-production-postgres-data=/var/lib/postgresql/data;"))
                if target == "supportflow-production-clamav-1":
                    return Completed(0, _inspect_line(image=DIGEST_CLAM, networks="supportflow-production-network,"))
                if target == audit.GATEWAY_CONTAINER:
                    return Completed(0, _inspect_line(image=DIGEST_NGINX, networks="supportflow-production-ingress,supportflow-staging-ingress,"))
                if target == "supportflow-ai-runtime-ai-service-1":
                    return Completed(0, _inspect_line(image=DIGEST_AI, networks="supportflow-ai-network,"))
                if target.startswith("supportflow-staging-"):
                    return Completed(0, _inspect_line(image=DIGEST_API, networks="supportflow-staging-ingress,"))
                return Completed(1, "", "Error: No such object: " + target)
            if argv[:3] == ["docker", "logs", "--tail"]:
                return Completed(0, f"Started OK {SECRET_SENTINEL} {DSN_SENTINEL}", "")
            if argv[:3] == ["docker", "volume", "ls"]:
                return Completed(0, "supportflow-production-postgres-data\nsupportflow-staging-postgres-data\n")
            if argv[:3] == ["docker", "volume", "inspect"]:
                return Completed(0, CREATED + "\n")
            if argv[:3] == ["docker", "network", "inspect"]:
                return Completed(0, "true\n" if "ai" in argv[4] or "scanner" in argv[4] else "false\n")
            if argv[:3] == ["docker", "ps", "-a"]:
                return Completed(0, "supportflow-production-api-1-1\nsupportflow-production-api-2-1\n")
            if argv[:2] == ["docker", "exec"]:
                joined = " ".join(argv)
                if "nginx" in argv and "-t" in argv:
                    return Completed(0, "", "nginx: configuration file ok")
                if "grep -qs" in joined:
                    return Completed(0, "P\nS\n")
                if "production-api" in argv[-1] and "getent" in joined:
                    return Completed(0, f"{FAKE_IP_1}\n{FAKE_IP_2}\n")
                if "8000" in joined:
                    return Completed(0, "PY:0:200\n")
                return Completed(0, "CURL:0:200\n")
            if argv[0] in ("journalctl", "dmesg"):
                return Completed(0, "normal kernel message\n")
            if argv[0] == "git":
                return Completed(0, "65c84f5d452ab00d36c65f64ac9481c4ad65325d\n")
            return Completed(1, "", "unexpected")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp, with_pending=True)
            report = audit.collect_audit(base=tmp, runner=runner)

        payload = json.dumps(report, sort_keys=True, separators=(",", ":"))
        self.assertTrue(audit.is_valid_audit_output(payload, "complete"))
        self.assertEqual(report["production_runtime_classification"], "production_running_ready")
        self.assertEqual(report["target_evidence_status"], "confirmed_production_artifacts")
        self.assertEqual(report["readiness_status"], "ready")
        self.assertTrue(report["release_state"]["current_matches_running"])
        self.assertTrue(report["release_state"]["has_pending_release"])
        self.assertTrue(report["release_state"]["has_verified_lkg_evidence"])
        self.assertTrue(report["probes"]["dns_production_api_from_gateway"]["matches_api_1"])
        self.assertTrue(report["probes"]["dns_production_api_from_gateway"]["matches_api_2"])
        self.assertEqual(report["probes"]["gateway_to_production_ready"]["http_code"], 200)
        self.assertTrue(report["volumes"]["production_postgres_volume"]["mounted_by_postgres"])
        for leak in (SECRET_SENTINEL, DSN_SENTINEL, FAKE_IP_1, FAKE_IP_2, "Password=", "Host="):
            self.assertNotIn(leak, payload)

    def test_distinguishes_stopped_missing_permission_and_wrong_target(self):
        # 1. Stopped production containers
        def stopped_runner(argv, **_kwargs):
            if argv[:3] == ["docker", "inspect", "--format"]:
                target = argv[4]
                if "Aliases" in argv[3]:
                    return Completed(0, "")
                if target in audit.PRODUCTION_CORE_CONTAINERS:
                    return Completed(0, _inspect_line(state="exited", health="none", oom="true", exit_code="137"))
                return Completed(1, "", "No such object")
            if argv[:3] == ["docker", "logs", "--tail"]:
                return Completed(0, "", "password authentication failed 28P01 " + DSN_SENTINEL)
            if argv[:3] == ["docker", "volume", "ls"]:
                return Completed(0, "supportflow-production-postgres-data\n")
            if argv[:3] == ["docker", "volume", "inspect"]:
                return Completed(0, CREATED + "\n")
            return Completed(1, "", "No such object")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp)
            rep_stopped = audit.collect_audit(base=tmp, runner=stopped_runner)
        self.assertEqual(rep_stopped["production_runtime_classification"], "production_stopped")
        self.assertIn("db_auth_failed", rep_stopped["containers"]["supportflow-production-api-1-1"]["error_flags"])
        self.assertTrue(rep_stopped["containers"]["supportflow-production-api-1-1"]["oom_killed"])
        self.assertNotIn(DSN_SENTINEL, json.dumps(rep_stopped))
        self.assertTrue(audit.is_valid_audit_output(json.dumps(rep_stopped), "complete"))

        # 2. Missing containers WITH production artifacts on host
        def missing_runner(argv, **_kwargs):
            if argv[:3] == ["docker", "inspect", "--format"]:
                target = argv[4]
                if target == audit.GATEWAY_CONTAINER or target.startswith("supportflow-staging-"):
                    return Completed(0, _inspect_line(image=DIGEST_NGINX))
                return Completed(1, "", "Error: No such object: " + target)
            if argv[:3] == ["docker", "volume", "ls"]:
                return Completed(0, "supportflow-production-postgres-data\n")
            if argv[:3] == ["docker", "volume", "inspect"]:
                return Completed(0, CREATED + "\n")
            if argv[:2] == ["docker", "exec"]:
                return Completed(0, "CURL:6:\n")
            return Completed(1, "", "No such object")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp)
            rep_missing = audit.collect_audit(base=tmp, runner=missing_runner)
        self.assertEqual(rep_missing["production_runtime_classification"], "production_missing")
        self.assertEqual(rep_missing["target_evidence_status"], "confirmed_production_artifacts")
        self.assertTrue(audit.is_valid_audit_output(json.dumps(rep_missing), "complete"))

        # 3. Missing containers AND NO production artifacts -> ambiguous/wrong target (must NOT infer from healthy staging/gateway!)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            def wrong_target_runner(argv, **_kwargs):
                if argv[:3] == ["docker", "volume", "ls"]:
                    return Completed(0, "supportflow-staging-postgres-data\n")
                return missing_runner(argv, **_kwargs)
            rep_wrong = audit.collect_audit(base=tmp, runner=wrong_target_runner)
        self.assertEqual(rep_wrong["production_runtime_classification"], "production_ambiguous_or_wrong_target")
        self.assertEqual(rep_wrong["target_evidence_status"], "no_production_artifacts")
        self.assertFalse(rep_wrong["release_state"]["has_verified_lkg_evidence"])

        # 4. Permission denied inspecting Docker
        def perm_runner(argv, **_kwargs):
            return Completed(1, "", "Got permission denied while trying to connect to the Docker daemon socket")

        with tempfile.TemporaryDirectory() as tmpdir:
            rep_perm = audit.collect_audit(base=Path(tmpdir), runner=perm_runner)
        self.assertEqual(rep_perm["production_runtime_classification"], "inspect_permission_denied")
        self.assertEqual(rep_perm["evidence_status"], "partial")
        self.assertTrue(audit.is_valid_audit_output(json.dumps(rep_perm), "partial"))

    def test_output_validator_rejects_leaks_and_unexpected_keys(self):
        def minimal_runner(argv, **_kwargs):
            return Completed(1, "", "No such object")

        with tempfile.TemporaryDirectory() as tmpdir:
            report = audit.collect_audit(base=Path(tmpdir), runner=minimal_runner)
        valid_json = json.dumps(report)
        self.assertTrue(audit.is_valid_audit_output(valid_json, "complete"))

        # Unexpected key
        bad_key = dict(report)
        bad_key["raw_logs"] = "hello"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad_key), "complete"))

        # Embedded IPv4 address
        bad_ip = dict(report)
        bad_ip["infra_git_sha"] = FAKE_IP_1
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad_ip), "complete"))

        # Embedded IPv6 address
        bad_ipv6 = dict(report)
        bad_ipv6["infra_git_sha"] = "2001:db8::1"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad_ipv6), "complete"))

        # Embedded DSN/secret
        bad_secret = dict(report)
        bad_secret["infra_git_sha"] = "Password=abc"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad_secret), "complete"))

        # Disallowed error flag
        bad_flag = json.loads(valid_json)
        bad_flag["containers"]["supportflow-production-api-1-1"]["error_flags"] = ["raw_secret_flag"]
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad_flag), "complete"))

        # Oversized output
        self.assertFalse(audit.is_valid_audit_output(" " * (audit.MAX_SSM_OUTPUT_BYTES + 10), "complete"))

        # Non-JSON raw stderr
        self.assertFalse(audit.is_valid_audit_output("Traceback (most recent call last):", "complete"))

    def test_ssm_remote_payload_executes_locally_with_integrity_check(self):
        raw = (ROOT / "scripts/audit_production_backend_readonly.py").read_bytes()
        payload_json, _ = audit.build_ssm_audit_parameters(raw)
        cmd = json.loads(payload_json)["commands"][0]
        # Replace python3 with current interpreter and run with stubbed empty PATH so nothing touches host Docker
        py_expr = cmd.split("python3 -E -s -c ", 1)[1].strip("'")
        proc = subprocess.run(
            [sys.executable, "-E", "-s", "-c", py_expr],
            env={"PATH": ""},
            capture_output=True,
            text=True,
            timeout=15,
        )
        # On a host with no docker in PATH, script exits 1 with valid partial JSON (never raw stderr/env/IPs)
        self.assertIn(proc.returncode, (0, 1))
        self.assertEqual(proc.stderr, "")
        self.assertTrue(audit.is_valid_audit_output(proc.stdout.strip(), "partial" if proc.returncode == 1 else "complete"))

        # Tampered hash must fail before exec
        tampered = py_expr.replace(hashlib.sha256(raw).hexdigest(), "0" * 64)
        bad_proc = subprocess.run(
            [sys.executable, "-E", "-s", "-c", tampered],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertNotEqual(bad_proc.returncode, 0)
        self.assertIn("integrity_mismatch", bad_proc.stderr)

    def test_script_syntax_and_no_raw_env_or_log_printing(self):
        script_path = ROOT / "scripts/audit_production_backend_readonly.py"
        src = script_path.read_text(encoding="utf-8")
        proc = subprocess.run([sys.executable, "-m", "py_compile", str(script_path)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("docker compose down", src)
        self.assertNotIn("docker restart", src)
        self.assertNotIn("docker start", src)
        self.assertNotIn("docker rm", src)


if __name__ == "__main__":
    unittest.main()
