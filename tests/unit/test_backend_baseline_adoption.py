import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import adopt_backend_baseline as adoption
import adopt_backend_baseline_ssm as adoption_ssm
import release_bundle


def ref(name, letter):
    return f"ghcr.io/supportflow-ai/{name}@sha256:" + letter * 64


class BackendBaselineAdoptionTests(unittest.TestCase):
    def test_backend_images_are_digest_pinned_and_web_image_is_not_adopted(self):
        text = (
            f"API_IMAGE={ref('servicedesk-api', 'a')}\n"
            f"WORKER_IMAGE={ref('servicedesk-worker', 'b')}\n"
            f"DATABASE_IMAGE={ref('servicedesk-database', 'c')}\n"
            "WEB_IMAGE=legacy-web:staging\n"
            "AI_IMAGE=legacy-ai:staging\n"
        )
        expected = {
            "servicedesk-api": ref("servicedesk-api", "a"),
            "servicedesk-worker": ref("servicedesk-worker", "b"),
            "servicedesk-database": ref("servicedesk-database", "c"),
        }
        self.assertEqual(adoption.parse_backend_images(text), expected)
        self.assertEqual(adoption_ssm.parse_images_env(text), expected)

    def test_backend_image_inventory_rejects_mutable_or_missing_refs(self):
        invalid = (
            "API_IMAGE=ghcr.io/supportflow-ai/servicedesk-api:staging\n"
            f"WORKER_IMAGE={ref('servicedesk-worker', 'b')}\n"
            f"DATABASE_IMAGE={ref('servicedesk-database', 'c')}\n"
        )
        with self.assertRaises(ValueError):
            adoption.parse_backend_images(invalid)
        with self.assertRaises(ValueError):
            adoption_ssm.parse_images_env(invalid)

    def test_ai_pointer_must_match_its_own_immutable_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            state = base / ".deploy-state" / "staging-ai-runtime"
            release_id = "ai-stg-123-1"
            digest = "f" * 64
            image = ref("ai-service", "e")
            release = state / "releases" / release_id / digest
            release.mkdir(parents=True)
            (release / "release.json").write_text(json.dumps({
                "releaseId": release_id,
                "images": {"ai-service": image},
            }), encoding="utf-8")
            (state / "current.json").write_text(json.dumps({
                "id": release_id, "sha256": digest, "ai": image,
            }), encoding="utf-8")
            self.assertEqual(adoption.verify_ai_pointer(base), image)

            (state / "current.json").write_text(json.dumps({
                "id": release_id, "sha256": digest, "ai": ref("ai-service", "a"),
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                adoption.verify_ai_pointer(base)

    def test_backend_live_repo_digest_verification_fails_closed(self):
        api = ref("servicedesk-api", "a")
        worker = ref("servicedesk-worker", "b")
        database = ref("servicedesk-database", "c")
        run = Mock(side_effect=[
            json.dumps([{"RepoDigests": [api]}]),
            json.dumps([{"RepoDigests": [worker]}]),
        ])
        adoption.verify_image_repo_digests(run, {
            "servicedesk-api": api,
            "servicedesk-worker": worker,
            "servicedesk-database": database,
        })
        self.assertEqual(run.call_count, 2)

        run = Mock(return_value=json.dumps([{"RepoDigests": []}]))
        with self.assertRaises(ValueError):
            adoption.verify_image_repo_digests(run, {
                "servicedesk-api": api,
                "servicedesk-worker": worker,
                "servicedesk-database": database,
            })

    def test_existing_backend_pointer_blocks_adoption_without_runtime_access(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            state = base / ".deploy-state" / "staging"
            state.mkdir(parents=True)
            (state / "current.json").write_text("{}", encoding="utf-8")
            args = type("Args", (), {})()
            with patch.object(adoption.host, "BASE", base):
                with self.assertRaisesRegex(ValueError, "current.json already exists"):
                    adoption.adopt(args)

    def test_adoption_verifies_repo_digests_for_live_backend_images(self):
        api = ref("servicedesk-api", "a")
        worker = ref("servicedesk-worker", "b")
        database = ref("servicedesk-database", "c")
        run = Mock(side_effect=[
            json.dumps([{"RepoDigests": [api]}]),
            json.dumps([{"RepoDigests": [worker]}]),
        ])
        adoption.verify_image_repo_digests(run, {
            "servicedesk-api": api,
            "servicedesk-worker": worker,
            "servicedesk-database": database,
        })
        self.assertEqual(run.call_count, 2)

    def test_preflight_is_read_only_and_refuses_existing_or_pending_backend_state(self):
        command = adoption_ssm.preflight_command()
        self.assertIn("current-images.env", command)
        self.assertIn("current.json", command)
        self.assertIn("pending.json", command)
        self.assertIn("deploy/.env.staging", command)
        self.assertIn("API_1_IPV4", command)
        self.assertIn("supportflow-staging-ingress", command)
        self.assertIn("__ENV_PREFLIGHT__", command)
        self.assertIn("ephemeral_ingress_keys", command)
        self.assertIn("unverified_ingress_keys", command)
        self.assertIn("com.docker.compose.project", command)
        self.assertIn("pools/staging.inc", command)
        self.assertNotIn("docker compose up", command)
        self.assertNotIn("docker compose down", command)
        self.assertNotIn("rm -rf", command)

    def test_preflight_python_allows_verified_ephemeral_api1_and_rejects_conflict_without_leaking_ips(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from types import SimpleNamespace

        command = adoption_ssm.preflight_command()
        marker = "python3 -E -s - \"$ENV_FILE\" <<'PY'\n"
        script = command.split(marker, 1)[1].split("\nPY\n", 1)[0]

        def env_text(**overrides):
            vals = {k: f"fixture-{k.lower()}" for k in adoption_ssm.REQUIRED_COMPOSE_ENV_KEYS}
            vals.update({k: "true" for k in adoption_ssm.STAGING_REQUIRED_ENV_KEYS})
            vals.update({
                "REVERSE_PROXY_GATEWAY_IPV4": "192.0.2.2",
                "API_2_IPV4": "192.0.2.4",
            })
            vals.pop("API_1_IPV4", None)
            vals.update(overrides)
            return "\n".join(f"{k}={v}" for k, v in vals.items()) + "\n"

        def run_preflight(env_path, pool_path, *, api1_project="supportflow-staging", bad_pool=False):
            script_local = script.replace(
                "POOL_FILE = Path('/var/lib/supportflow/pools/staging.inc')",
                f"POOL_FILE = Path({str(pool_path)!r})",
            )
            net = json.dumps([{
                "IPAM": {"Config": [{"Subnet": "192.0.2.0/28", "IPRange": "192.0.2.8/29"}]},
                "Containers": {
                    "g": {"Name": "supportflow-gateway-gateway-1", "IPv4Address": "192.0.2.2/28"},
                    "a1": {"Name": "supportflow-staging-api-1-1", "IPv4Address": "192.0.2.3/28"},
                    "a2": {"Name": "supportflow-staging-api-2-1", "IPv4Address": "192.0.2.4/28"},
                },
            }])
            if bad_pool:
                pool_path.write_text("server 192.0.2.9:8080;\n", encoding="utf-8")
            else:
                pool_path.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")

            def fake_run(argv, **kwargs):
                name = argv[2]
                ips = {
                    "supportflow-gateway-gateway-1": ("192.0.2.2", None),
                    "supportflow-staging-api-1-1": ("192.0.2.3", ("api-1", api1_project)),
                    "supportflow-staging-api-2-1": ("192.0.2.4", ("api-2", "supportflow-staging")),
                }
                ip, meta = ips[name]
                labels = {}
                if meta:
                    labels = {"com.docker.compose.service": meta[0], "com.docker.compose.project": meta[1]}
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps([{
                        "Config": {"Labels": labels},
                        "NetworkSettings": {"Networks": {"supportflow-staging-ingress": {"IPAddress": ip}}},
                    }]),
                    stderr="",
                )

            out, err = io.StringIO(), io.StringIO()
            rc = 0
            with patch("subprocess.check_output", return_value=net), \
                 patch("subprocess.run", side_effect=fake_run), \
                 patch("sys.argv", ["preflight", str(env_path)]), \
                 redirect_stdout(out), redirect_stderr(err):
                try:
                    exec(compile(script_local, "<preflight>", "exec"), {"__name__": "__main__"})
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
            return rc, out.getvalue(), err.getvalue()

        with tempfile.TemporaryDirectory() as td:
            env_path = Path(td) / ".env.staging"
            pool_path = Path(td) / "staging.inc"

            env_path.write_text(env_text(), encoding="utf-8")
            rc, out, err = run_preflight(env_path, pool_path)
            self.assertEqual(rc, 0, err)
            report = json.loads(out.split("__ENV_PREFLIGHT__", 1)[1])
            self.assertEqual(report["ephemeral_ingress_keys"], ["API_1_IPV4"])
            self.assertEqual(report["unverified_ingress_keys"], [])
            self.assertEqual(report["ingress_mismatches"], [])
            self.assertNotIn("192.0.2.", out + err)
            self.assertNotIn("/28", out + err)
            self.assertNotIn("fixture-", out + err)

            env_path.write_text(env_text(API_1_IPV4="192.0.2.9"), encoding="utf-8")
            rc, out, err = run_preflight(env_path, pool_path)
            self.assertEqual(rc, 1)
            report = json.loads(out.split("__ENV_PREFLIGHT__", 1)[1])
            self.assertEqual(report["ingress_mismatches"], ["API_1_IPV4"])
            self.assertNotIn("192.0.2.", out + err)

            env_path.write_text(env_text(), encoding="utf-8")
            rc, out, err = run_preflight(env_path, pool_path, api1_project="other-project")
            self.assertEqual(rc, 1)
            report = json.loads(out.split("__ENV_PREFLIGHT__", 1)[1])
            self.assertEqual(report["unverified_ingress_keys"], ["API_1_IPV4"])
            self.assertNotIn("192.0.2.", out + err)

            rc, out, err = run_preflight(env_path, pool_path, bad_pool=True)
            self.assertEqual(rc, 1)
            report = json.loads(out.split("__ENV_PREFLIGHT__", 1)[1])
            self.assertFalse(report["pool_matches_expected"])
            self.assertEqual(report["unverified_ingress_keys"], ["API_1_IPV4"])
            self.assertEqual(report["ingress_mismatches"], ["API_2_IPV4"])
            self.assertNotIn("192.0.2.", out + err)

    def test_adoption_bundle_contains_only_backend_release_assets(self):
        manifest = {
            "releaseId": "baseline-stg-test-1",
            "images": {
                "servicedesk-api": ref("servicedesk-api", "a"),
                "servicedesk-worker": ref("servicedesk-worker", "b"),
                "servicedesk-database": ref("servicedesk-database", "c"),
            },
        }
        data = release_bundle.package(manifest, "staging", "1" * 40)
        meta = release_bundle.verify(data, release_bundle.sha(data), "staging")
        self.assertIn("scripts/adopt_backend_baseline.py", meta["hashes"])
        self.assertNotIn("scripts/adopt_backend_baseline_ssm.py", meta["hashes"])
        self.assertNotIn("scripts/deploy_ai_runtime_ec2.sh", meta["hashes"])

    def test_production_bundle_does_not_include_staging_adoption_code(self):
        self.assertNotIn("scripts/adopt_backend_baseline.py", release_bundle.paths("production"))
        self.assertIn("scripts/adopt_backend_baseline.py", release_bundle.paths("staging"))

    def test_adoption_workflow_is_manual_staging_only_and_requires_explicit_confirmation(self):
        workflow = (ROOT / ".github/workflows/staging-backend-baseline-adoption.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("ADOPT_STAGING_BACKEND_BASELINE", workflow)
        self.assertIn("github.ref == 'refs/heads/staging'", workflow)
        self.assertIn("environment: staging", workflow)
        self.assertIn("adopt_backend_baseline_ssm.py", workflow)
        self.assertNotIn("refs/heads/main", workflow)
        self.assertNotIn("production", workflow.lower())
        self.assertNotIn("docker compose up -d", workflow.lower())

    def test_gateway_contract_blocks_adoption_before_writing_state_without_requiring_31_migrations(self):
        from release_gateway import verify_staging_gateway_contract

        default_conf = (ROOT / "nginx" / "conf.d" / "default.conf").read_text(encoding="utf-8")
        wrapped_nginx = "http {\n" + default_conf + "\n}\n"
        expected_ips = ("192.0.2.3", "192.0.2.4")

        def make_run(mounts=None, state="running", nginx_dump=wrapped_nginx, nginx_test_ok=True):
            if mounts is None:
                mounts = [
                    {"Destination": "/etc/nginx/pools", "Source": "/var/lib/supportflow/pools", "RW": False},
                    {"Destination": "/etc/nginx/availability", "Source": "/var/lib/supportflow/availability", "RW": False},
                ]

            def fake_run(*argv):
                if argv[:3] == ("docker", "inspect", "supportflow-gateway-gateway-1"):
                    return json.dumps([{"State": {"Status": state}, "Mounts": mounts}])
                if argv[-2:] == ("nginx", "-t"):
                    if not nginx_test_ok:
                        raise RuntimeError("nginx-stderr-secret-marker")
                    return ""
                if argv[-2:] == ("nginx", "-T"):
                    return nginx_dump
                raise AssertionError(f"Unexpected command: {argv}")

            return fake_run

        with tempfile.TemporaryDirectory() as td:
            pool = Path(td) / "staging.inc"
            ready = Path(td) / "staging.ready"
            pool.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")
            ready.write_text("", encoding="utf-8")

            # Valid release contract passes with zero DB/migration/unaccent queries.
            verify_staging_gateway_contract(make_run(), expected_ips, pool_path=pool, ready_path=ready)

            # Missing staging.ready fails closed.
            ready.unlink()
            with self.assertRaisesRegex(ValueError, "ready flag"):
                verify_staging_gateway_contract(make_run(), expected_ips, pool_path=pool, ready_path=ready)
            ready.write_text("", encoding="utf-8")

            # Wrong pool fails closed without leaking IP.
            pool.write_text("server 192.0.2.9:8080;\n", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                verify_staging_gateway_contract(make_run(), expected_ips, pool_path=pool, ready_path=ready)
            self.assertNotIn("192.0.2.", str(ctx.exception))
            pool.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")

            # RW mount or wrong source fails closed.
            bad_mounts = [
                {"Destination": "/etc/nginx/pools", "Source": "/var/lib/supportflow/pools", "RW": True},
                {"Destination": "/etc/nginx/availability", "Source": "/var/lib/supportflow/availability", "RW": False},
            ]
            with self.assertRaisesRegex(ValueError, "mounts"):
                verify_staging_gateway_contract(make_run(mounts=bad_mounts), expected_ips, pool_path=pool, ready_path=ready)

            # Legacy direct DNS routing fails closed without leaking raw config.
            legacy_conf = (
                "http { server { server_name api-staging.example.invalid; "
                "location / { proxy_pass http://staging-api:8080; } } }"
            )
            with self.assertRaises(ValueError) as ctx:
                verify_staging_gateway_contract(make_run(nginx_dump=legacy_conf), expected_ips, pool_path=pool, ready_path=ready)
            self.assertNotIn("staging-api", str(ctx.exception))

            # Missing staging.ready 503 guard in proxying server block fails closed.
            no_guard_conf = wrapped_nginx.replace(
                "if (!-f /etc/nginx/availability/staging.ready) { return 503; }", ""
            )
            with self.assertRaisesRegex(ValueError, "ready guard"):
                verify_staging_gateway_contract(make_run(nginx_dump=no_guard_conf), expected_ips, pool_path=pool, ready_path=ready)

            # Gateway stopped fails closed.
            with self.assertRaisesRegex(ValueError, "not running"):
                verify_staging_gateway_contract(make_run(state="exited"), expected_ips, pool_path=pool, ready_path=ready)

            # nginx -t failure fails closed without leaking stderr.
            def failing_nginx_run(*argv):
                if argv[:3] == ("docker", "inspect", "supportflow-gateway-gateway-1"):
                    return make_run()(*argv)
                import subprocess
                raise subprocess.CalledProcessError(1, argv, stderr="nginx-stderr-secret-marker")

            with self.assertRaises(ValueError) as ctx:
                verify_staging_gateway_contract(failing_nginx_run, expected_ips, pool_path=pool, ready_path=ready)
            self.assertNotIn("nginx-stderr-secret-marker", str(ctx.exception))

        # adopt() must invoke verify_staging_gateway_contract before writing current.json or releases.
        adopt_src = (ROOT / "scripts" / "adopt_backend_baseline.py").read_text(encoding="utf-8")
        self.assertIn("verify_staging_gateway_contract(", adopt_src)
        self.assertLess(
            adopt_src.index("verify_staging_gateway_contract("),
            adopt_src.index("os.replace(root, final_root)"),
        )
        self.assertNotIn("unaccent", adopt_src.lower())
        self.assertNotIn("EXPECTED_MIGRATIONS", adopt_src)


if __name__ == "__main__":
    unittest.main()
