import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("assemble_release", ROOT / "scripts/assemble_release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseManifestTests(unittest.TestCase):
    def artifacts(self):
        # Synthetic fixtures, never published images.
        return [{"repository": "supportflow-ai/" + repo, "commit": "a" * 40,
                 "images": {name: "ghcr.io/supportflow-ai/" + name + "@sha256:" + "b" * 64}}
                for name, (_, repo) in release.IMAGES.items()]

    def assemble(self, artifacts):
        return release.assemble(artifacts, "synthetic-release", "20261102192104_AddAttachmentUploadIntents", b"contract")

    def test_accepts_complete_digest_set_and_records_source_contract(self):
        result = self.assemble(self.artifacts())
        self.assertEqual(len(result["images"]), 5)
        self.assertEqual(len(result["sources"]), 3)
        self.assertEqual(result["aiContractVersion"], "v1")
        self.assertEqual(len(result["aiContractSha256"]), 64)

    def test_rejects_tags_empty_digests_and_foreign_registries(self):
        for ref in ("ghcr.io/supportflow-ai/servicedesk-api:latest", "ghcr.io/supportflow-ai/servicedesk-api@",
                    "untrusted.invalid/servicedesk-api@sha256:" + "b" * 64):
            with self.subTest(ref=ref):
                artifacts = self.artifacts()
                artifacts[0]["images"]["servicedesk-api"] = ref
                with self.assertRaises(ValueError):
                    self.assemble(artifacts)

    def test_rejects_incomplete_or_duplicate_image_sets(self):
        for artifacts in (self.artifacts()[:-1], self.artifacts() + [self.artifacts()[0]]):
            with self.assertRaises(ValueError):
                self.assemble(artifacts)

    def test_rejects_mixed_backend_commits(self):
        artifacts = self.artifacts()
        artifacts[1]["commit"] = "c" * 40
        with self.assertRaisesRegex(ValueError, "cùng SHA"):
            self.assemble(artifacts)

    def test_rejects_wrong_repository_and_short_commit(self):
        for key, value in (("repository", "other/ai-it-service-desk"), ("commit", "abcdef0")):
            artifacts = self.artifacts()
            artifacts[0][key] = value
            with self.assertRaises(ValueError):
                self.assemble(artifacts)


_TEST_ENV_DIR = tempfile.TemporaryDirectory(prefix="supportflow-infra-tests-")
TEST_ENV_FILE = Path(_TEST_ENV_DIR.name) / "compose.env"
TEST_ENV_FILE.write_text(
    "\n".join([
        "APP_ENVIRONMENT=Development",
        "API_IMAGE=servicedesk-api:local",
        "WORKER_IMAGE=servicedesk-worker:local",
        "DATABASE_IMAGE=servicedesk-database:local",
        "WEB_IMAGE=servicedesk-web:local",
        "POSTGRES_PASSWORD=synthetic-database-password",
        "RUNTIME_DATABASE_CONNECTION_STRING=Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk;Password=synthetic-database-password",
        "MIGRATION_DATABASE_CONNECTION_STRING=Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk;Password=synthetic-database-password",
        "JWT_SECRET_KEY=synthetic-jwt-signing-key",
        "DEMO_PASSWORD=synthetic-disposable-demo-password",
        "OTP_KEY=local-test-value",
    ]) + "\n",
    encoding="utf-8",
)


class ReleaseComposeTests(unittest.TestCase):
    def config(self, environment, *compose_files, env_file="deploy/example.env", **overrides):
        env = dict(os.environ, DEPLOY_ENV=environment)
        for image, (variable, _) in release.IMAGES.items():
            env[variable] = "ghcr.io/supportflow-ai/" + image + "@sha256:" + "b" * 64
        for variable in ("BACKEND_API_DOCKERFILE", "BACKEND_WORKER_DOCKERFILE", "BACKEND_MIGRATOR_DOCKERFILE"):
            env.pop(variable, None)
        env.update({"CLAMAV_CONFIG_PATH": "/candidate/config/clamav/clamd.conf"})
        if environment == "staging":
            env["AI_RUNTIME_NETWORK_NAME"] = "supportflow-staging-ai-network"
        else:
            env["AI_ENABLED"] = "false"
            env["KNOWLEDGE_INDEX_ENABLED"] = "false"
        env.update(overrides)
        compose_args = [arg for filename in (compose_files or ("deploy/compose.release.yml",))
                        for arg in ("-f", filename)]
        result = subprocess.run(["docker", "compose", "--env-file", env_file, *compose_args,
                                 "config", "--format", "json"],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_application_services_have_no_sibling_build_context(self):
        config = self.config("staging")
        for name in ("api-1", "api-2", "worker", "migration", "seed-roles"):
            with self.subTest(service=name):
                service = config["services"][name]
                self.assertNotIn("build", service)
                self.assertRegex(service["image"], r"@sha256:[a-f0-9]{64}$")

    def test_system_and_release_run_migration_before_seeding_and_starting_backend(self):
        for filename in ("deploy/compose.system.yml", "deploy/compose.release.yml"):
            with self.subTest(compose=filename):
                services = self.config("staging", filename)["services"]
                migration = services["migration"]
                seed = services["seed-roles"]
                self.assertIsNone(migration.get("entrypoint"))
                self.assertIsNone(seed.get("entrypoint"))
                self.assertEqual(migration["command"], ["migrate"])
                self.assertEqual(seed["command"], ["seed-roles"])
                self.assertEqual(migration["restart"], "no")
                self.assertEqual(seed["restart"], "no")
                self.assertEqual(migration["depends_on"]["postgres"]["condition"], "service_healthy")
                self.assertEqual(seed["depends_on"]["migration"]["condition"], "service_completed_successfully")
                self.assertEqual(migration["environment"], seed["environment"])
                artifact = "build" if filename.endswith("system.yml") else "image"
                self.assertEqual(migration[artifact], seed[artifact])
                for name in ("api-1", "api-2", "worker"):
                    dependencies = services[name]["depends_on"]
                    for prerequisite in ("seed-roles",):
                        self.assertEqual(dependencies[prerequisite]["condition"], "service_completed_successfully")

    def test_source_builds_support_current_and_pinned_migrator_dockerfiles(self):
        current = "src/backend/Hosts/Migrator/Dockerfile"
        previous = "src/backend/ServiceDesk.Migrator/Dockerfile"
        legacy = "src/backend/ServiceDesk.Database/Dockerfile"
        for files, env_file, migrate in (
                (["deploy/compose.system.yml"], "deploy/example.env", "migration"),
                (["compose.yaml", "compose.local.yaml"], TEST_ENV_FILE, "migrate")):
            for expected, overrides in ((current, {}), (previous, {"BACKEND_MIGRATOR_DOCKERFILE": previous}),
                                        (legacy, {"BACKEND_MIGRATOR_DOCKERFILE": legacy})):
                with self.subTest(compose=files, dockerfile=expected):
                    services = self.config("staging", *files, env_file=env_file, **overrides)["services"]
                    for name in (migrate, "seed-roles"):
                        self.assertEqual(services[name]["build"]["dockerfile"], expected)

    def test_source_builds_support_current_and_previous_api_and_worker_dockerfiles(self):
        layouts = (
            ("src/backend/Hosts/Api/Dockerfile", "src/backend/Hosts/Worker/Dockerfile", {}),
            ("src/backend/ServiceDesk.Api/Dockerfile", "src/backend/ServiceDesk.Worker/Dockerfile",
             {"BACKEND_API_DOCKERFILE": "src/backend/ServiceDesk.Api/Dockerfile",
              "BACKEND_WORKER_DOCKERFILE": "src/backend/ServiceDesk.Worker/Dockerfile"}))
        for files, env_file, apis in (
                (["deploy/compose.system.yml"], "deploy/example.env", ("api-1", "api-2")),
                (["compose.yaml", "compose.local.yaml"], TEST_ENV_FILE, ("api-1", "api-2"))):
            for api, worker, overrides in layouts:
                with self.subTest(compose=files, dockerfile=api):
                    services = self.config("staging", *files, env_file=env_file, **overrides)["services"]
                    for name in apis:
                        self.assertEqual(services[name]["build"]["dockerfile"], api)
                    self.assertEqual(services["worker"]["build"]["dockerfile"], worker)

    def test_staging_and_production_have_distinct_volumes_and_private_networks(self):
        stage, production = self.config("staging"), self.config("production")
        self.assertTrue({value["name"] for value in stage["volumes"].values()}.isdisjoint(
            {value["name"] for value in production["volumes"].values()}))
        self.assertNotEqual(stage["networks"]["supportflow-network"]["name"],
                            production["networks"]["supportflow-network"]["name"])
        self.assertNotEqual(stage["networks"]["proxy-ingress"]["name"],
                            production["networks"]["proxy-ingress"]["name"])
        self.assertEqual(stage["networks"]["proxy-ingress"]["name"], "supportflow-staging-ingress")
        self.assertEqual(production["networks"]["proxy-ingress"]["name"], "supportflow-production-ingress")
        self.assertTrue(stage["networks"]["proxy-ingress"]["external"])
        self.assertTrue(production["networks"]["proxy-ingress"]["external"])

    def test_release_apis_share_external_ingress_and_trust_only_gateway(self):
        config = self.config("staging", REVERSE_PROXY_GATEWAY_IPV4="172.29.240.2")
        services = config["services"]
        ingress_members = {name for name, service in services.items()
                           if "proxy-ingress" in service.get("networks", {})}
        self.assertEqual(ingress_members, {"api-1", "api-2"})
        self.assertTrue(config["networks"]["proxy-ingress"]["external"])
        self.assertEqual(config["networks"]["proxy-ingress"]["name"], "supportflow-staging-ingress")
        self.assertNotIn("gateway", services)
        self.assertNotIn("web", services)
        for name in ("api-1", "api-2"):
            api = services[name]
            self.assertEqual(api["environment"]["ReverseProxy__KnownProxies__0"], "172.29.240.2")
            self.assertFalse(any(key.startswith("ReverseProxy__KnownNetworks")
                                 for key in api["environment"]))
            self.assertNotIn("ports", api)
            self.assertEqual(api["networks"]["proxy-ingress"]["aliases"], ["staging-api"])
            self.assertEqual(api["networks"]["proxy-ingress"]["ipv4_address"],
                             "172.29.241.3" if name=="api-1" else "172.29.241.4")

    def test_shared_gateway_has_fixed_ingress_ip_and_publishes_tls(self):
        config = self.config("production", "deploy/compose.gateway.yml",
                             GATEWAY_IPV4="172.29.240.2", TLS_CERT_DIR="/tmp/test-tls")
        gateway = config["services"]["gateway"]
        self.assertEqual(gateway["networks"]["production-ingress"]["ipv4_address"], "172.29.240.2")
        self.assertEqual(set(gateway["networks"]), {"production-ingress", "staging-ingress"})
        self.assertEqual([(port["target"], port["published"]) for port in gateway["ports"]],
                         [(80, "80"), (443, "443")])
        self.assertTrue(config["networks"]["production-ingress"]["external"])
        self.assertTrue(config["networks"]["staging-ingress"]["external"])

    def test_gateway_routes_both_api_hosts_over_tls_and_overwrites_forwarded_for(self):
        config = (ROOT / "nginx/conf.d/default.conf").read_text(encoding="utf-8")
        self.assertNotIn("$proxy_add_x_forwarded_for", config)
        self.assertEqual(config.count("proxy_set_header X-Forwarded-For $remote_addr;"), 2)
        self.assertIn("api.vonguyenanhkiet.id.vn", config)
        self.assertIn("api-staging.vonguyenanhkiet.id.vn", config)
        self.assertIn("return 301 https://$host$request_uri;", config)
        self.assertIn("ssl_certificate_key /etc/nginx/tls/privkey.pem;", config)
        for target in ("production", "staging"):
            self.assertIn(f"include /etc/nginx/pools/{target}.inc;", config)
            self.assertIn(f"if (!-f /etc/nginx/availability/{target}.ready) {{ return 503; }}", config)
            self.assertIn(f"proxy_pass http://{target}_api;", config)
        self.assertEqual(config.count("proxy_next_upstream off;"), 2)
        self.assertIn("listen 80 default_server;", config)
        self.assertIn("listen 443 ssl default_server;", config)
        self.assertIn("location ^~ /internal {", config)

    def test_backend_uses_r2_credentials_and_real_ai_settings(self):
        services = self.config("staging")["services"]
        for name in ("api-1", "api-2", "worker"):
            env = services[name]["environment"]
            self.assertEqual(env["R2__Endpoint"], "https://<ACCOUNT_ID>.r2.cloudflarestorage.com")
            self.assertEqual(env["R2__Bucket"], "supportflow-staging")
            self.assertTrue(env["R2__AccessKeyId"])
            self.assertTrue(env["R2__SecretAccessKey"])
            self.assertFalse(any(key.startswith("Minio__") for key in env))
        self.assertNotIn("minio", services)
        self.assertNotIn("minio-init", services)
        self.assertNotIn("ai-service", services)
        for name in ("api-1", "api-2", "worker"):
            self.assertEqual(
                services[name]["environment"]["Ai__Endpoint"],
                "http://ai-service:8000",
            )


    def test_only_backend_services_join_the_private_ai_network(self):
        config = self.config("staging")
        services = config["services"]
        self.assertTrue(config["networks"]["ai-runtime"]["external"])
        self.assertEqual(config["networks"]["ai-runtime"]["name"], "supportflow-staging-ai-network")
        for name in ("api-1", "api-2", "worker"):
            self.assertIn("ai-runtime", services[name]["networks"])
        for name in ("postgres", "migration", "seed-roles", "clamav"):
            self.assertNotIn("ai-runtime", services[name]["networks"])

    def test_ai_runtime_compose_is_internal_and_has_no_database_or_published_ports(self):
        env = dict(os.environ)
        env["AI_IMAGE"] = "ghcr.io/supportflow-ai/ai-service@sha256:" + "b" * 64
        env["AI_PRODUCTION_PROFILE_TOKEN"] = "q" * 64
        result = subprocess.run(
            ["docker", "compose", "--env-file", "deploy/ai-runtime.env.example",
             "-f", "deploy/compose.ai-ec2.yml", "config", "--format", "json"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        ai = config["services"]["ai-service"]
        self.assertNotIn("ports", ai)
        self.assertEqual(set(ai["networks"]), {"production-ai"})
        self.assertEqual(ai["mem_limit"], str(4 * 1024**3))
        self.assertEqual(ai["cpus"], 1.5)
        self.assertNotIn("Database__ConnectionString", ai["environment"])
        self.assertEqual(config["networks"]["production-ai"]["name"], "supportflow-production-ai-network")
        self.assertTrue(config["networks"]["production-ai"]["external"])

    def test_release_uses_separate_migration_and_runtime_database_credentials(self):
        services = self.config(
            "staging",
            MIGRATOR_DATABASE_CONNECTION_STRING=(
                "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=migrator"
            ),
            APP_DATABASE_CONNECTION_STRING=(
                "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_app;Password=runtime"
            ),
        )["services"]

        migration = services["migration"]["environment"]["Database__ConnectionString"]
        self.assertEqual(services["seed-roles"]["environment"]["Database__ConnectionString"], migration)
        self.assertIn("Username=servicedesk_migrator", migration)
        self.assertEqual(
            services["api-1"]["environment"]["Database__ConnectionString"],
            "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_app;Password=runtime",
        )
        for name in ("api-2", "worker"):
            self.assertEqual(
                services[name]["environment"]["Database__ConnectionString"],
                services["api-1"]["environment"]["Database__ConnectionString"],
            )
        self.assertNotIn("servicedesk_app", migration)

    def test_release_requires_private_healthy_clamav_for_api_and_worker(self):
        config = self.config("staging")
        services = config["services"]
        scanner = services["clamav"]
        self.assertEqual(scanner["image"], "clamav/clamav@sha256:64e30c0bf976198024deb3dc6d5cfe2485fb969c0f73549ba0fdb364b9469614")
        self.assertNotIn("ports", scanner)
        self.assertEqual(set(scanner["networks"]), {"scanner-network", "scanner-updates"})
        self.assertTrue(config["networks"]["scanner-network"]["internal"])
        self.assertEqual(scanner["volumes"][0]["target"], "/var/lib/clamav")
        self.assertEqual(scanner["volumes"][1]["target"], "/etc/clamav/clamd.conf")
        self.assertTrue(scanner["volumes"][1]["read_only"])
        for name in ("api-1", "api-2", "worker"):
            service = services[name]
            self.assertIn("scanner-network", service["networks"])
            self.assertEqual(service["environment"]["Attachments__MalwareScanning__Host"], "clamav")
            self.assertEqual(service["environment"]["Attachments__MalwareScanning__Port"], "3310")
            self.assertEqual(service["depends_on"]["clamav"]["condition"], "service_healthy")
        self.assertNotIn("scanner-network", services["postgres"]["networks"])
        self.assertNotIn("scanner-updates", services["api-1"]["networks"])
        self.assertNotIn("scanner-updates", services["worker"]["networks"])

    def test_release_fails_compose_validation_without_clamav_config_path(self):
        env = dict(os.environ, DEPLOY_ENV="staging", CLAMAV_CONFIG_PATH="")
        for image, (variable, _) in release.IMAGES.items():
            env[variable] = "ghcr.io/supportflow-ai/" + image + "@sha256:" + "b" * 64
        result = subprocess.run(
            ["docker", "compose", "--env-file", "deploy/example.env",
             "-f", "deploy/compose.release.yml", "config", "--quiet"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CLAMAV_CONFIG_PATH", result.stderr)

    def test_production_keeps_ai_capabilities_disabled(self):
        services = self.config("production")["services"]
        for name in ("api-1", "api-2", "worker"):
            environment = services[name]["environment"]
            self.assertEqual(environment["Ai__Enabled"], "false")
            self.assertEqual(environment["KnowledgeIndex__Enabled"], "false")

    def test_active_compose_profiles_do_not_configure_minio(self):
        profiles = (
            ("docker-compose.yml", "example.env"),
            ("compose.yaml", TEST_ENV_FILE),
            ("deploy/compose.system.yml", "deploy/example.env"),
            ("deploy/compose.release.yml", "deploy/example.env"),
        )
        for filename, env_file in profiles:
            with self.subTest(compose=filename):
                services = self.config("staging", filename, env_file=env_file)["services"]
                self.assertNotIn("minio", services)
                self.assertNotIn("minio-init", services)
                for service in services.values():
                    environment = service.get("environment", {})
                    self.assertFalse(any(key.startswith("Minio__") for key in environment))
                    self.assertFalse(any(key.startswith("MINIO_") for key in environment))
                    self.assertFalse(any(key.startswith("STORAGE_") for key in environment))
                gateway = services.get("gateway") or services.get("nginx")
                if gateway:
                    self.assertFalse(any(":9000" in str(port) for port in gateway.get("ports", [])))

    def test_release_uses_private_ec2_ai_endpoint_and_keeps_ai_features_disabled(self):
        services = self.config("staging")["services"]
        self.assertRegex(services["postgres"]["image"], r"^pgvector/pgvector:0\.8\.1-pg17-bookworm@sha256:[a-f0-9]{64}$")
        self.assertNotIn("ai-service", services)
        for name in ("api-1", "api-2", "worker"):
            config = services[name]["environment"]
            self.assertEqual(config["Ai__Endpoint"], "http://ai-service:8000")
            self.assertEqual(config["KnowledgeIndex__Enabled"], "true")
            self.assertEqual(config["KnowledgeIndex__Endpoint"], "http://ai-service:8000")
            self.assertEqual(config["Ai__Enabled"], "true")
            self.assertTrue(config["Ai__BearerToken"])
            self.assertEqual(config["KnowledgeIndex__BearerToken"], config["Ai__BearerToken"])

    def test_production_capable_stacks_wire_cors_smtp_and_dataprotection(self):
        for filename, env_file in (
            ("deploy/compose.system.yml", "deploy/example.env"),
            ("deploy/compose.release.yml", "deploy/example.env"),
        ):
            with self.subTest(compose=filename):
                cfg = self.config(
                    "staging",
                    filename,
                    env_file=env_file,
                    ALLOWED_ORIGIN="https://app.test.invalid",
                    SMTP_HOST="smtp.test.invalid",
                    SMTP_FROM_ADDRESS="no-reply@test.invalid",
                    DATA_PROTECTION_KEYS_PATH="/var/lib/servicedesk/dataprotection-keys",
                    DATA_PROTECTION_APPLICATION_NAME="supportflow-test",
                )
                self.assertIn("dataprotection-keys", cfg["volumes"])
                for api in ("api-1", "api-2"):
                    env = cfg["services"][api]["environment"]
                    self.assertEqual(env["AllowedOrigins__0"], "https://app.test.invalid")
                for svc in ("api-1", "api-2", "worker"):
                    env = cfg["services"][svc]["environment"]
                    self.assertEqual(env["Email__Smtp__Host"], "smtp.test.invalid")
                    self.assertEqual(env["Email__Smtp__FromAddress"], "no-reply@test.invalid")
                    self.assertEqual(env["DataProtection__KeysPath"], "/var/lib/servicedesk/dataprotection-keys")
                    self.assertEqual(env["DataProtection__ApplicationName"], "supportflow-test")
                    mounts = {m["target"]: m for m in cfg["services"][svc]["volumes"]}
                    self.assertEqual(mounts["/var/lib/servicedesk/dataprotection-keys"]["source"], "dataprotection-keys")

        root_cfg = self.config(
            "production",
            "compose.yaml",
            env_file=TEST_ENV_FILE,
            ALLOWED_ORIGIN="https://app.test.invalid",
            SMTP_HOST="smtp.test.invalid",
            SMTP_FROM_ADDRESS="no-reply@test.invalid",
            DATA_PROTECTION_KEYS_PATH="/var/lib/servicedesk/dataprotection-keys",
            DATA_PROTECTION_APPLICATION_NAME="supportflow-test",
        )
        self.assertIn("dataprotection-keys", root_cfg["volumes"])
        for api in ("api-1", "api-2"):
            self.assertEqual(root_cfg["services"][api]["environment"]["AllowedOrigins__0"], "https://app.test.invalid")
        for svc in ("api-1", "api-2", "worker"):
            env = root_cfg["services"][svc]["environment"]
            self.assertEqual(env["Email__Smtp__Host"], "smtp.test.invalid")
            self.assertEqual(env["Email__Smtp__FromAddress"], "no-reply@test.invalid")
            self.assertEqual(env["DataProtection__KeysPath"], "/var/lib/servicedesk/dataprotection-keys")
            self.assertEqual(env["DataProtection__ApplicationName"], "supportflow-test")
            mounts = {m["target"]: m for m in root_cfg["services"][svc]["volumes"]}
            self.assertEqual(mounts["/var/lib/servicedesk/dataprotection-keys"]["source"], "dataprotection-keys")
        for env_rel in ("example.env", "deploy/example.env"):
            env_text = (ROOT / env_rel).read_text(encoding="utf-8")
            self.assertIn("DATA_PROTECTION_KEYS_PATH=\n", env_text)
            self.assertIn("DATA_PROTECTION_APPLICATION_NAME=", env_text)
            self.assertIn("ensure_dataprotection_volume_owner", env_text)
            self.assertIn("does NOT call ensure_dataprotection_volume_owner()", env_text)
        compose_json = json.loads((ROOT / "compose.yaml").read_text(encoding="utf-8"))
        self.assertIn("ensure_dataprotection_volume_owner()", compose_json.get("x-dataprotection-warning", ""))
        for svc in ("api-1", "api-2", "worker"):
            self.assertIn(
                "ensure_dataprotection_volume_owner()",
                compose_json["services"][svc].get("x-dataprotection-warning", ""),
            )
        self.assertIn(
            "ensure_dataprotection_volume_owner()",
            compose_json["volumes"]["dataprotection-keys"].get("x-dataprotection-warning", ""),
        )


class WorkflowContractTests(unittest.TestCase):
    def test_disposable_demo_password_avoids_compose_interpolation(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn('              "!@#%^&*()-_=+",', workflow)
        self.assertNotIn('              "!@#$%^&*()-_=+",', workflow)

    def test_r2_live_smoke_skips_when_optional_ci_credentials_are_missing(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        gate = workflow.split("  r2-live-smoke:", 1)[1]
        missing_credentials = gate.split('echo "configured=true"', 1)[0]

        self.assertIn('echo "configured=false" >> "$GITHUB_OUTPUT"', missing_credentials)
        self.assertIn(
            'echo "::warning::R2 CI credentials are not configured; live R2 smoke is skipped"',
            missing_credentials,
        )
        self.assertIn("exit 0", missing_credentials)
        self.assertNotIn("exit 1", missing_credentials)
        self.assertIn('echo "configured=true" >> "$GITHUB_OUTPUT"', gate)
        self.assertEqual(
            gate.count("if: steps.gate.outputs.configured == 'true'"),
            3,
        )


if __name__ == "__main__":
    unittest.main()
