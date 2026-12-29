import base64
import hashlib
import json
import os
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
DIGEST_DB_ALT = "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "9" * 64
DIGEST_AI = "ghcr.io/supportflow-ai/ai-service@sha256:" + "d" * 64
DIGEST_PG = "pgvector/pgvector:0.8.1-pg17-bookworm@sha256:" + "e" * 64
DIGEST_PG_ALT = "pgvector/pgvector:0.8.1-pg17-bookworm@sha256:" + "8" * 64
DIGEST_NGINX = "nginx:stable-alpine3.24@sha256:" + "f" * 64
DIGEST_CLAM = "clamav/clamav@sha256:" + "1" * 64
IMAGE_ID = "sha256:" + "2" * 64
CREATED = "2026-12-20T10:00:00Z"
SECRET_SENTINEL = "SUPER_SECRET_PASSWORD_XYZ"
DSN_SENTINEL = "Host=10.0.0.99;Port=5432;Database=prod;Username=app;Password=SUPER_SECRET_PASSWORD_XYZ"
FAKE_IP_1 = "172.29.240.3"
FAKE_IP_2 = "172.29.240.4"
FAKE_IP_ROGUE = "172.29.240.99"
FAKE_ACCT = "123456789012"
FAKE_ROLE_ARN = f"arn:aws:iam::{FAKE_ACCT}:role/SupportFlowDeployRole"
FAKE_INSTANCE = "i-0123456789abcdef0"


class Completed:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _inspect_line(
    state="running",
    health="healthy",
    oom="false",
    exit_code="0",
    restarts="0",
    image=DIGEST_API,
    networks="supportflow-production-ingress,supportflow-production-network,",
    volumes="",
):
    return (
        f"{state}|{health}|{oom}|{exit_code}|{restarts}|"
        f"{CREATED}|{CREATED}|{IMAGE_ID}|{image}|{networks}|{volumes}"
    )


def _make_state_dir(
    tmp: Path,
    *,
    with_env=True,
    with_current=True,
    with_prev=True,
    with_pending=False,
    compose_pg_digest=DIGEST_PG,
    state_pg_digest=None,
):
    if with_env:
        env_dir = tmp / "deploy"
        env_dir.mkdir(parents=True, exist_ok=True)
        (env_dir / ".env.production").write_text(
            f"APP_DATABASE_CONNECTION_STRING={DSN_SENTINEL}\nJWT_SECRET_KEY={SECRET_SENTINEL}\n",
            encoding="utf-8",
        )
        pg_line = f"    image: {compose_pg_digest}\n" if compose_pg_digest else ""
        (env_dir / "compose.release.yml").write_text(
            f"services:\n  postgres:\n{pg_line}  api-1:\n    image: ${{API_IMAGE}}\n",
            encoding="utf-8",
        )
    state_dir = tmp / ".deploy-state/production"
    state_dir.mkdir(parents=True, exist_ok=True)
    if with_current:
        extra_pg = f"POSTGRES_IMAGE={state_pg_digest}\n" if state_pg_digest else ""
        (state_dir / "current-images.env").write_text(
            f"API_IMAGE={DIGEST_API}\nWORKER_IMAGE={DIGEST_WORKER}\nDATABASE_IMAGE={DIGEST_DB}\n{extra_pg}EXTRA_SECRET={SECRET_SENTINEL}\n",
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
        os.utime(rel / "images.env", (1900000000.0, 1900000000.0))


def _make_ready_runner(
    *,
    nginx_rc=0,
    nginx_err="",
    upstream_out="P\nS\n",
    dns_out=f"{FAKE_IP_1}\n{FAKE_IP_2}\n",
    dns_rc=0,
    api1_alias="production-api,\n",
    api2_alias="production-api,\n",
    api1_probe="CURL:0:200\n",
    api2_probe="CURL:0:200\n",
    gw_probe="CURL:0:200\n",
    gw_state="running",
    gw_health="healthy",
    gw_inspect_override=None,
    clamav_health="healthy",
    migration_digest=DIGEST_DB,
    migration_override=None,
    seed_digest=DIGEST_DB,
    pg_digest=DIGEST_PG,
    volume_override=None,
):
    def runner(argv, **_kwargs):
        if argv[:3] == ["docker", "inspect", "--format"]:
            fmt, target = argv[3], argv[4]
            if target == audit.GATEWAY_CONTAINER and gw_inspect_override is not None and "Aliases" not in fmt and ".IPAddress" not in fmt:
                return gw_inspect_override
            if target == "supportflow-production-migration-1" and migration_override is not None and "Aliases" not in fmt:
                return migration_override
            if "Aliases" in fmt:
                return Completed(0, api1_alias if "api-1" in target else api2_alias)
            if ".IPAddress" in fmt:
                return Completed(0, (FAKE_IP_1 if "api-1" in target else FAKE_IP_2) + "\n")
            if target == "supportflow-production-api-1-1":
                return Completed(0, _inspect_line(image=DIGEST_API))
            if target == "supportflow-production-api-2-1":
                return Completed(0, _inspect_line(image=DIGEST_API))
            if target == "supportflow-production-worker-1":
                return Completed(0, _inspect_line(health="none", image=DIGEST_WORKER, networks="supportflow-production-network,"))
            if target == "supportflow-production-postgres-1":
                return Completed(0, _inspect_line(image=pg_digest, networks="supportflow-production-network,", volumes="supportflow-production-postgres-data=/var/lib/postgresql/data;"))
            if target == "supportflow-production-clamav-1":
                return Completed(0, _inspect_line(health=clamav_health, image=DIGEST_CLAM, networks="supportflow-production-network,"))
            if target == "supportflow-production-migration-1":
                return Completed(0, _inspect_line(state="exited", health="none", image=migration_digest, networks="supportflow-production-network,"))
            if target == "supportflow-production-seed-roles-1":
                return Completed(0, _inspect_line(state="exited", health="none", image=seed_digest, networks="supportflow-production-network,"))
            if target == audit.GATEWAY_CONTAINER:
                return Completed(0, _inspect_line(state=gw_state, health=gw_health, image=DIGEST_NGINX, networks="supportflow-production-ingress,supportflow-staging-ingress,"))
            if target == "supportflow-ai-runtime-ai-service-1":
                return Completed(0, _inspect_line(image=DIGEST_AI, networks="supportflow-ai-network,"))
            if target.startswith("supportflow-staging-"):
                return Completed(0, _inspect_line(image=DIGEST_API, networks="supportflow-staging-ingress,"))
            return Completed(1, "", "Error: No such object: " + target)
        if argv[:3] == ["docker", "logs", "--tail"]:
            return Completed(0, f"Started OK {SECRET_SENTINEL} {DSN_SENTINEL}", "")
        if argv[:3] == ["docker", "volume", "ls"]:
            if volume_override is not None:
                return volume_override
            return Completed(0, "supportflow-production-postgres-data\nsupportflow-staging-postgres-data\n")
        if argv[:3] == ["docker", "volume", "inspect"]:
            return Completed(0, CREATED + "\n")
        if argv[:3] == ["docker", "network", "inspect"]:
            return Completed(0, "true\n" if "ai" in argv[4] or "scanner" in argv[4] else "false\n")
        if argv[:3] == ["docker", "ps", "-a"]:
            return Completed(0, "supportflow-production-api-1-1\nsupportflow-production-api-2-1\n")
        if argv[:2] == ["docker", "exec"]:
            container = argv[2]
            joined = " ".join(argv)
            if "nginx" in argv and "-t" in argv:
                return Completed(nginx_rc, "", nginx_err)
            if "grep -qs" in joined:
                return Completed(0, upstream_out)
            if "production-api" in argv[-1] and "getent" in joined:
                return Completed(dns_rc, dns_out, "")
            if "8000" in joined:
                return Completed(0, "PY:0:200\n")
            if container == "supportflow-production-api-1-1":
                return Completed(0, api1_probe)
            if container == "supportflow-production-api-2-1":
                return Completed(0, api2_probe)
            if container == audit.GATEWAY_CONTAINER and "production-api" in argv[-1]:
                return Completed(0, gw_probe)
            return Completed(0, "CURL:0:200\n")
        if argv[0] in ("journalctl", "dmesg"):
            return Completed(0, "normal kernel message\n")
        if argv[0] == "git":
            return Completed(0, "65c84f5d452ab00d36c65f64ac9481c4ad65325d\n")
        return Completed(1, "", "unexpected")

    return runner


class ProductionBackendAuditTests(unittest.TestCase):
    def test_workflow_guardrails_environment_production_and_no_raw_output(self):
        wf = (ROOT / ".github/workflows/production-backend-audit.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("\n  push:", wf)
        self.assertNotIn("\n  pull_request:", wf)
        self.assertNotIn("\n  schedule:", wf)
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'", wf)
        self.assertIn("environment: production", wf)
        self.assertIn('[[ "$GITHUB_EVENT_NAME" == "workflow_dispatch" ]]', wf)
        self.assertIn('[[ "$GITHUB_REF" == "refs/heads/main" ]]', wf)
        self.assertIn("contents: read", wf)
        self.assertIn("id-token: write", wf)
        self.assertNotIn("packages:", wf)
        self.assertNotIn("StandardErrorContent", wf)
        self.assertIn("verify_sts_identity", wf)
        self.assertIn("verify_ssm_destination", wf)
        self.assertIn("actions/checkout@11d5960a326750d5838078e36cf38b85af677262", wf)
        self.assertIn("aws-actions/configure-aws-credentials@7474bc4690e29a8392af63c5b98e7449536d5c3a", wf)
        self.assertIn("is_valid_audit_output", wf)
        self.assertIn("build_ssm_audit_parameters", wf)
        self.assertIn("classify_ssm_send_error", wf)
        self.assertIn("describe-instance-information", wf)
        self.assertNotIn("docker logs", wf)
        self.assertNotIn("ss -lntup", wf)
        self.assertNotIn("ip -brief", wf)

    def test_sts_and_ssm_destination_verification_without_leaking_ids(self):
        good_sts = json.dumps({
            "UserId": "AROAFAKE:SupportFlowProductionReadOnlyAudit",
            "Account": FAKE_ACCT,
            "Arn": f"arn:aws:sts::{FAKE_ACCT}:assumed-role/SupportFlowDeployRole/SupportFlowProductionReadOnlyAudit",
        })
        ok, status = audit.verify_sts_identity(good_sts, FAKE_ROLE_ARN)
        self.assertTrue(ok)
        self.assertEqual(status, "matched_configured_role")

        for label, bad_json, expected in (
            ("wrong_account", json.dumps({"Account": "999999999999", "Arn": f"arn:aws:sts::999999999999:assumed-role/SupportFlowDeployRole/SupportFlowProductionReadOnlyAudit"}), "sts_account_mismatch"),
            ("wrong_role", json.dumps({"Account": FAKE_ACCT, "Arn": f"arn:aws:sts::{FAKE_ACCT}:assumed-role/OtherRole/SupportFlowProductionReadOnlyAudit"}), "sts_role_mismatch"),
            ("wrong_session", json.dumps({"Account": FAKE_ACCT, "Arn": f"arn:aws:sts::{FAKE_ACCT}:assumed-role/SupportFlowDeployRole/OtherSession"}), "sts_session_mismatch"),
            ("bad_json", "not-json", "sts_json_invalid"),
        ):
            with self.subTest(label=label):
                ok, st = audit.verify_sts_identity(bad_json, FAKE_ROLE_ARN)
                self.assertFalse(ok)
                self.assertEqual(st, expected)
                self.assertNotIn(FAKE_ACCT, st)

        good_ssm = json.dumps({"InstanceInformationList": [{"InstanceId": FAKE_INSTANCE, "PingStatus": "Online", "PlatformType": "Linux"}]})
        self.assertEqual(audit.verify_ssm_destination(good_ssm, FAKE_INSTANCE), (True, "online_linux_instance"))

        for label, bad_ssm, expected in (
            ("missing", json.dumps({"InstanceInformationList": []}), "ssm_target_missing"),
            ("ambiguous", json.dumps({"InstanceInformationList": [{"InstanceId": FAKE_INSTANCE}, {"InstanceId": "i-0000000000000001"}]}), "ssm_target_ambiguous"),
            ("mismatch", json.dumps({"InstanceInformationList": [{"InstanceId": "i-0000000000000001", "PingStatus": "Online", "PlatformType": "Linux"}]}), "ssm_target_mismatch"),
            ("offline", json.dumps({"InstanceInformationList": [{"InstanceId": FAKE_INSTANCE, "PingStatus": "ConnectionLost", "PlatformType": "Linux"}]}), "ssm_target_not_online"),
            ("windows", json.dumps({"InstanceInformationList": [{"InstanceId": FAKE_INSTANCE, "PingStatus": "Online", "PlatformType": "Windows"}]}), "ssm_target_not_linux"),
        ):
            with self.subTest(label=label):
                ok, st = audit.verify_ssm_destination(bad_ssm, FAKE_INSTANCE)
                self.assertFalse(ok)
                self.assertEqual(st, expected)
                self.assertNotIn(FAKE_INSTANCE, st)

    def test_ssm_payload_compression_integrity_and_size_limit(self):
        raw = (ROOT / "scripts/audit_production_backend_readonly.py").read_bytes()
        payload_json, metrics = audit.build_ssm_audit_parameters(raw)
        self.assertLess(metrics["parameters_json_bytes"], audit.MAX_SSM_PARAMETERS_BYTES)
        self.assertLess(metrics["parameters_json_bytes"], 30000)
        parsed = json.loads(payload_json)
        self.assertEqual(list(parsed.keys()), ["commands"])
        cmd = parsed["commands"][0]
        m = re.search(r'b64decode\("([A-Za-z0-9+/=]+)"\)', cmd)
        self.assertIsNotNone(m)
        self.assertEqual(zlib.decompress(base64.b64decode(m.group(1))), raw)
        self.assertIn(hashlib.sha256(raw).hexdigest(), cmd)
        with self.assertRaises(ValueError):
            audit.build_ssm_audit_parameters(raw, max_parameters_bytes=100)

    def test_full_ready_good_control_with_exact_digests_and_no_leaks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp, with_pending=True)
            report = audit.collect_audit(base=tmp, runner=_make_ready_runner())

        payload = json.dumps(report, sort_keys=True, separators=(",", ":"))
        self.assertTrue(audit.is_valid_audit_output(payload, "complete"))
        self.assertEqual(report["production_runtime_classification"], "production_running_ready")
        self.assertEqual(report["target_evidence_status"], "confirmed_production_artifacts")
        self.assertEqual(report["host_identity_status"], "production_evidence_present")
        self.assertEqual(report["destination_identity_status"], "unverified")
        self.assertEqual(report["readiness_status"], "ready")
        dc = report["release_state"]["digest_comparison"]
        self.assertEqual(dc["api_1_vs_api_image"], "match")
        self.assertEqual(dc["api_2_vs_api_image"], "match")
        self.assertEqual(dc["worker_vs_worker_image"], "match")
        self.assertEqual(dc["migration_vs_database_image_migrator"], "match")
        self.assertEqual(dc["seed_roles_vs_database_image_migrator"], "match")
        self.assertEqual(dc["postgres_server_vs_postgres_image"], "match")
        self.assertEqual(dc["postgres_expected_source"], "compose_release_pin")
        self.assertTrue(report["release_state"]["current_matches_running"])
        self.assertTrue(report["release_state"]["has_pending_release"])
        self.assertTrue(report["release_state"]["has_verified_lkg_evidence"])
        self.assertEqual(report["probes"]["dns_production_api_from_gateway"]["unexpected_address_count"], 0)
        for leak in (SECRET_SENTINEL, DSN_SENTINEL, FAKE_IP_1, FAKE_IP_2, "Password=", "Host="):
            self.assertNotIn(leak, payload)

    def test_repro_1_readiness_rejects_nginx_dns_alias_and_gateway_probe_failures(self):
        cases = [
            ("nginx_fail", {"nginx_rc": 1, "nginx_err": "syntax error"}, "production_running_not_ready", "not_ready", "complete"),
            ("nginx_timeout", {"nginx_rc": 124, "nginx_err": ""}, "audit_incomplete", "unknown", "partial"),
            ("missing_upstream", {"upstream_out": "S\n"}, "production_running_not_ready", "not_ready", "complete"),
            ("dns_unresolved", {"dns_out": ""}, "production_running_not_ready", "not_ready", "complete"),
            ("dns_only_api1", {"dns_out": f"{FAKE_IP_1}\n"}, "production_running_not_ready", "not_ready", "complete"),
            ("dns_rogue_ip", {"dns_out": f"{FAKE_IP_1}\n{FAKE_IP_2}\n{FAKE_IP_ROGUE}\n"}, "production_running_not_ready", "not_ready", "complete"),
            ("alias_missing_api2", {"api2_alias": ""}, "production_running_not_ready", "not_ready", "complete"),
            ("gateway_502", {"gw_probe": "CURL:0:502\n"}, "production_running_not_ready", "not_ready", "complete"),
            ("gateway_timeout", {"gw_probe": "CURL:28:000\n"}, "audit_incomplete", "unknown", "partial"),
            ("api1_503", {"api1_probe": "CURL:0:503\n"}, "production_running_not_ready", "not_ready", "complete"),
            ("gw_unhealthy", {"gw_health": "unhealthy"}, "production_running_not_ready", "not_ready", "complete"),
            ("clamav_starting", {"clamav_health": "starting"}, "production_running_not_ready", "not_ready", "complete"),
            ("combined_nginx_dns_gw502", {"nginx_rc": 1, "dns_out": f"{FAKE_IP_1}\n", "gw_probe": "CURL:0:502\n"}, "production_running_not_ready", "not_ready", "complete"),
        ]
        for label, kwargs, exp_cls, exp_ready, exp_ev in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    _make_state_dir(tmp)
                    report = audit.collect_audit(base=tmp, runner=_make_ready_runner(**kwargs))
                self.assertNotEqual(report["production_runtime_classification"], "production_running_ready")
                self.assertEqual(report["production_runtime_classification"], exp_cls)
                self.assertEqual(report["readiness_status"], exp_ready)
                self.assertEqual(report["evidence_status"], exp_ev)
                self.assertTrue(audit.is_valid_audit_output(json.dumps(report), exp_ev))

    def test_repro_2_postgres_and_migrator_digest_contract(self):
        # Mismatch on migrator DATABASE_IMAGE vs postgres server POSTGRES_IMAGE
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp)
            rep_mig_mismatch = audit.collect_audit(base=tmp, runner=_make_ready_runner(migration_digest=DIGEST_DB_ALT))
        dc = rep_mig_mismatch["release_state"]["digest_comparison"]
        self.assertEqual(dc["migration_vs_database_image_migrator"], "mismatch")
        self.assertEqual(dc["postgres_server_vs_postgres_image"], "match")
        self.assertFalse(rep_mig_mismatch["release_state"]["current_matches_running"])

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp)
            rep_pg_mismatch = audit.collect_audit(base=tmp, runner=_make_ready_runner(pg_digest=DIGEST_PG_ALT))
        dc2 = rep_pg_mismatch["release_state"]["digest_comparison"]
        self.assertEqual(dc2["postgres_server_vs_postgres_image"], "mismatch")
        self.assertEqual(dc2["migration_vs_database_image_migrator"], "match")

        # Missing evidence must NOT infer match
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp, compose_pg_digest=None)
            rep_missing_ev = audit.collect_audit(
                base=tmp,
                runner=_make_ready_runner(migration_override=Completed(1, "", "No such object")),
            )
        dc3 = rep_missing_ev["release_state"]["digest_comparison"]
        self.assertEqual(dc3["migration_vs_database_image_migrator"], "unknown_missing_evidence")
        self.assertEqual(dc3["postgres_server_vs_postgres_image"], "unknown_missing_evidence")
        self.assertEqual(dc3["postgres_expected_source"], "missing")
        self.assertIsNone(rep_missing_ev["release_state"]["current_matches_running"])

        # Explicit POSTGRES_IMAGE in state overrides compose pin
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp, compose_pg_digest=DIGEST_PG, state_pg_digest=DIGEST_PG_ALT)
            rep_state_pg = audit.collect_audit(base=tmp, runner=_make_ready_runner(pg_digest=DIGEST_PG_ALT))
        dc4 = rep_state_pg["release_state"]["digest_comparison"]
        self.assertEqual(dc4["postgres_expected_source"], "state_postgres_image")
        self.assertEqual(dc4["postgres_server_vs_postgres_image"], "match")

    def test_repro_3_and_4_stopped_missing_incomplete_and_staging_only(self):
        # Permission denied / timeout / daemon unavailable must NOT look like stopped or missing
        for label, err_ret, exp_cls in (
            ("perm_denied", Completed(1, "", "Got permission denied while trying to connect to the Docker daemon socket"), "inspect_permission_denied"),
            ("daemon_down", Completed(1, "", "Cannot connect to the Docker daemon at unix:///var/run/docker.sock"), "docker_unavailable"),
            ("inspect_timeout", Completed(124, "", ""), "audit_incomplete"),
        ):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    rep = audit.collect_audit(base=Path(tmpdir), runner=lambda argv, **k: err_ret)
                self.assertEqual(rep["production_runtime_classification"], exp_cls)
                self.assertEqual(rep["readiness_status"], "unknown")
                self.assertEqual(rep["evidence_status"], "partial")
                self.assertEqual(rep["target_evidence_status"], "unknown")
                self.assertEqual(rep["host_identity_status"], "unverified")
                self.assertIsNone(rep["volumes"]["production_postgres_volume"]["present"])
                self.assertIsNone(rep["containers"]["supportflow-production-api-1-1"]["oom_killed"])
                self.assertTrue(audit.is_valid_audit_output(json.dumps(rep), "partial"))

        # Gateway inspect timeout while production containers look running -> audit_incomplete + partial + unknown
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _make_state_dir(tmp)
            rep_gw_to = audit.collect_audit(base=tmp, runner=_make_ready_runner(gw_inspect_override=Completed(124, "", "")))
        self.assertEqual(rep_gw_to["production_runtime_classification"], "audit_incomplete")
        self.assertEqual(rep_gw_to["readiness_status"], "unknown")
        self.assertEqual(rep_gw_to["evidence_status"], "partial")

        # Stopped production containers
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
        self.assertEqual(rep_stopped["readiness_status"], "not_ready")
        self.assertEqual(rep_stopped["host_identity_status"], "production_evidence_present")
        self.assertIn("db_auth_failed", rep_stopped["containers"]["supportflow-production-api-1-1"]["error_flags"])
        self.assertNotIn(DSN_SENTINEL, json.dumps(rep_stopped))

        # Staging-only host (no production containers, no production artifacts)
        def staging_only_runner(argv, **_kwargs):
            if argv[:3] == ["docker", "inspect", "--format"]:
                target = argv[4]
                if target == audit.GATEWAY_CONTAINER or target.startswith("supportflow-staging-"):
                    return Completed(0, _inspect_line(image=DIGEST_NGINX))
                return Completed(1, "", "Error: No such object: " + target)
            if argv[:3] == ["docker", "volume", "ls"]:
                return Completed(0, "supportflow-staging-postgres-data\n")
            if argv[:3] == ["docker", "volume", "inspect"]:
                return Completed(0, CREATED + "\n")
            if argv[:2] == ["docker", "exec"]:
                return Completed(0, "CURL:6:\n")
            return Completed(1, "", "No such object")

        with tempfile.TemporaryDirectory() as tmpdir:
            rep_stg = audit.collect_audit(base=Path(tmpdir), runner=staging_only_runner)
        self.assertEqual(rep_stg["production_runtime_classification"], "production_ambiguous_or_wrong_target")
        self.assertEqual(rep_stg["host_identity_status"], "staging_only_detected")
        self.assertEqual(rep_stg["destination_identity_status"], "unverified")
        self.assertFalse(rep_stg["release_state"]["has_verified_lkg_evidence"])
        self.assertTrue(audit.is_valid_audit_output(json.dumps(rep_stg), "complete"))

    def test_output_validator_rejects_leaks_and_invalid_schemas(self):
        def clean_missing_runner(argv, **_k):
            if argv[:3] == ["docker", "volume", "ls"]:
                return Completed(0, "")
            return Completed(1, "", "No such object")

        with tempfile.TemporaryDirectory() as tmpdir:
            report = audit.collect_audit(base=Path(tmpdir), runner=clean_missing_runner)
        valid_json = json.dumps(report)
        self.assertTrue(audit.is_valid_audit_output(valid_json, "complete"))

        for mutate in (
            lambda d: d.__setitem__("raw_logs", "hello"),
            lambda d: d.__setitem__("infra_git_sha", FAKE_IP_1),
            lambda d: d.__setitem__("infra_git_sha", "2001:db8::1"),
            lambda d: d.__setitem__("infra_git_sha", "Password=abc"),
            lambda d: d.__setitem__("infra_git_sha", FAKE_INSTANCE),
            lambda d: d["containers"]["supportflow-production-api-1-1"].__setitem__("error_flags", ["raw_secret_flag"]),
            lambda d: d["release_state"]["digest_comparison"].__setitem__("postgres_server_vs_postgres_image", "guessed_ok"),
            lambda d: d.__setitem__("destination_identity_status", "verified"),
        ):
            copy = json.loads(valid_json)
            mutate(copy)
            self.assertFalse(audit.is_valid_audit_output(json.dumps(copy), "complete"))

        self.assertFalse(audit.is_valid_audit_output(" " * (audit.MAX_SSM_OUTPUT_BYTES + 10), "complete"))
        self.assertFalse(audit.is_valid_audit_output("Traceback (most recent call last):", "complete"))

    def test_ssm_remote_payload_executes_locally_with_integrity_check(self):
        raw = (ROOT / "scripts/audit_production_backend_readonly.py").read_bytes()
        payload_json, _ = audit.build_ssm_audit_parameters(raw)
        cmd = json.loads(payload_json)["commands"][0]
        py_expr = cmd.split("python3 -E -s -c ", 1)[1].strip("'")
        proc = subprocess.run([sys.executable, "-E", "-s", "-c", py_expr], env={"PATH": ""}, capture_output=True, text=True, timeout=15)
        self.assertIn(proc.returncode, (0, 1))
        self.assertEqual(proc.stderr, "")
        self.assertTrue(audit.is_valid_audit_output(proc.stdout.strip(), "partial" if proc.returncode == 1 else "complete"))

        tampered = py_expr.replace(hashlib.sha256(raw).hexdigest(), "0" * 64)
        bad_proc = subprocess.run([sys.executable, "-E", "-s", "-c", tampered], capture_output=True, text=True, timeout=10)
        self.assertNotEqual(bad_proc.returncode, 0)
        self.assertIn("integrity_mismatch", bad_proc.stderr)


if __name__ == "__main__":
    unittest.main()
