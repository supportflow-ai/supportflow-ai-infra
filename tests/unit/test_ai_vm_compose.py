import json
import os
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class AiVmComposeTests(unittest.TestCase):
    def test_production_ec2_runtime_keeps_backend_token_and_private_profile_token_separate(self):
        token = "p" * 64
        command = ["docker","compose","--env-file","deploy/ai-runtime.env.example",
                   "-f","deploy/compose.ai-ec2.yml","config","--format","json"]
        env = dict(os.environ, AI_IMAGE="ghcr.io/supportflow-ai/ai-service@sha256:"+"e"*64,
                   AI_PRODUCTION_S2S_TOKEN=token, AI_PRODUCTION_PROFILE_TOKEN="q" * 64,
                   AI_EMBEDDING_CACHE_REVISION="prd-ci-v1")
        result = subprocess.run(command,env=env,cwd=ROOT,capture_output=True,check=True)
        config = json.loads(result.stdout)
        service = config["services"]["ai-service"]
        self.assertEqual(config["name"], "supportflow-production-ai-runtime")
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_SERVICE_TOKEN"], token)
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN"], "q" * 64)
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_ENVIRONMENT"], "production")
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_CLASSIFIER_PROVIDER"], "rule")
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER"], "rule")
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER"], "ml")
        self.assertNotIn("ports", service)
        self.assertEqual(config["networks"]["production-ai"]["name"], "supportflow-production-ai-network")
        self.assertEqual(config["volumes"]["embedding-model-cache"]["name"],
                         "supportflow-production-ai-embedding-cache-prd-ci-v1")
        failed = subprocess.run(command,env={**env,"AI_PRODUCTION_S2S_TOKEN":""},
                                cwd=ROOT,capture_output=True)
        self.assertNotEqual(failed.returncode,0)


    def test_staging_runtime_isolated_and_uses_ci_bundled_models(self):
        command = [
            "docker", "compose", "--env-file", "deploy/ai-staging-runtime.env.example",
            "-f", "deploy/compose.ai-staging-ec2.yml", "config", "--format", "json",
        ]
        image = "ghcr.io/supportflow-ai/ai-service@sha256:" + "a" * 64
        token = "s" * 64
        revision = "local-e5-v1"
        env = dict(os.environ, AI_IMAGE=image, AI_STAGING_S2S_TOKEN=token,
                   AI_EMBEDDING_CACHE_REVISION=revision)
        result = subprocess.run(command, env=env, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        service = config["services"]["ai-service"]
        environment = service["environment"]

        self.assertEqual(config["name"], "supportflow-staging-ai-runtime")
        self.assertEqual(service["image"], image)
        self.assertNotIn("ports", service)
        self.assertEqual(environment["SUPPORTFLOW_AI_ENVIRONMENT"], "staging")
        self.assertEqual(environment["SUPPORTFLOW_AI_AUTH_ENABLED"], "true")
        self.assertEqual(environment["SUPPORTFLOW_AI_SERVICE_TOKEN"], token)
        self.assertEqual(environment["SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER"], "ml")
        self.assertEqual(environment["SUPPORTFLOW_AI_CLASSIFIER_MODEL_DIR"], "/opt/ml-model")
        self.assertEqual(environment["SUPPORTFLOW_AI_EMBEDDING_PROVIDER"], "local-e5")
        self.assertEqual(environment["SUPPORTFLOW_AI_EMBEDDING_CACHE_DIR"], "/opt/models")
        self.assertNotIn("SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN", environment)
        self.assertFalse(any("DATABASE" in key or "POSTGRES" in key for key in environment))

        self.assertEqual(config["networks"]["staging-ai"]["name"], "supportflow-staging-ai-network")
        self.assertTrue(config["networks"]["staging-ai"]["external"])
        cache = service["volumes"][0]
        self.assertEqual(cache["target"], "/opt/models")
        self.assertTrue(cache["read_only"])
        self.assertEqual(config["volumes"]["embedding-model-cache"]["name"],
                         "supportflow-staging-ai-embedding-cache-" + revision)

        for key in ("AI_IMAGE", "AI_STAGING_S2S_TOKEN", "AI_EMBEDDING_CACHE_REVISION"):
            failed_env = dict(env)
            failed_env[key] = ""
            failed = subprocess.run(command, env=failed_env, cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0, key)

    def test_release_stack_can_select_staging_ai_network_without_changing_production_default(self):
        command = [
            "docker", "compose", "--env-file", "deploy/example.env",
            "-f", "deploy/compose.release.yml", "config", "--format", "json",
        ]
        env = dict(os.environ)
        env.update({
            "DEPLOY_ENV": "staging",
            "AI_RUNTIME_NETWORK_NAME": "supportflow-staging-ai-network",
            "CLAMAV_CONFIG_PATH": "/tmp/clamd.conf",
            "POSTGRES_PASSWORD": "p" * 32,
            "MIGRATOR_DATABASE_CONNECTION_STRING": "Host=db;Database=db;Username=u;Password=p",
            "APP_DATABASE_CONNECTION_STRING": "Host=db;Database=db;Username=u;Password=p",
            "API_1_IPV4": "172.29.241.3",
            "API_2_IPV4": "172.29.241.4",
            "REVERSE_PROXY_GATEWAY_IPV4": "172.29.241.2",
            "JWT_SECRET_KEY": "j" * 64,
            "OTP_KEY": "b" * 44,
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_ADDRESS": "noreply@example.test",
            "ALLOWED_ORIGIN": "https://staging.example.test",
            "R2_ENDPOINT": "https://example.r2.cloudflarestorage.com",
            "R2_ACCESS_KEY_ID": "access",
            "R2_SECRET_ACCESS_KEY": "secret",
            "R2_BUCKET": "supportflow-staging",
            "AI_S2S_BEARER_TOKEN": "s" * 64,
            "AI_IMAGE": "ghcr.io/supportflow-ai/ai-service@sha256:" + "a" * 64,
            "API_IMAGE": "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "b" * 64,
            "WORKER_IMAGE": "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "c" * 64,
            "DATABASE_IMAGE": "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "d" * 64,
        })
        staging = subprocess.run(command, env=env, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(staging.returncode, 0, staging.stderr)
        staging_config = json.loads(staging.stdout)
        self.assertEqual(staging_config["networks"]["ai-runtime"]["name"],
                         "supportflow-staging-ai-network")

        production_env = dict(env)
        production_env["DEPLOY_ENV"] = "production"
        production_env["AI_RUNTIME_NETWORK_NAME"] = "supportflow-production-ai-network"
        production_env["API_1_IPV4"] = "172.29.240.3"
        production_env["API_2_IPV4"] = "172.29.240.4"
        production_env["REVERSE_PROXY_GATEWAY_IPV4"] = "172.29.240.2"
        production = subprocess.run(command, env=production_env, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(production.returncode, 0, production.stderr)
        production_config = json.loads(production.stdout)
        self.assertEqual(production_config["networks"]["ai-runtime"]["name"],
                         "supportflow-production-ai-network")

    def test_ai_service_binds_only_to_wireguard_address_and_has_no_database_access(self):
        env = dict(os.environ)
        result = subprocess.run(
            ["docker", "compose", "--env-file", "deploy/ai-vm.env.example",
             "-f", "deploy/compose.ai-vm.yml", "config", "--format", "json"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

        config = json.loads(result.stdout)
        service = config["services"]["ai-service"]
        self.assertRegex(service["image"], r"^ghcr.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}$")
        self.assertEqual(len(service["ports"]), 1)
        port = service["ports"][0]
        self.assertEqual(port["host_ip"], "10.100.0.2")
        self.assertEqual(port["published"], "8000")
        self.assertEqual(port["target"], 8000)
        self.assertEqual(config["name"], "supportflow-ai-shared")
        self.assertNotIn("0.0.0.0", str(service["ports"]))
        environment = service["environment"]
        self.assertIn("SUPPORTFLOW_AI_SERVICE_TOKEN", environment)
        self.assertFalse(any("DATABASE" in key or "POSTGRES" in key for key in environment))
        self.assertNotIn("depends_on", service)
        self.assertEqual(service["restart"], "unless-stopped")
        self.assertEqual(service["healthcheck"]["test"][0], "CMD")


if __name__ == "__main__":
    unittest.main()
