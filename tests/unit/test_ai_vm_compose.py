import json
import os
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class AiVmComposeTests(unittest.TestCase):
    def test_ec2_requires_two_independent_tokens(self):
        tokens = dict(AI_STAGING_S2S_TOKEN="s"*64, AI_PRODUCTION_S2S_TOKEN="p"*64)
        command = ["docker","compose","--env-file","deploy/ai-runtime.env.example",
                   "-f","deploy/compose.ai-ec2.yml","config","--format","json"]
        env = dict(os.environ, AI_IMAGE="ghcr.io/supportflow-ai/ai-service@sha256:"+"e"*64, **tokens)
        result = subprocess.run(command,env=env,cwd=ROOT,capture_output=True,check=True)
        service = json.loads(result.stdout)["services"]["ai-service"]
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_SERVICE_TOKEN"],tokens["AI_STAGING_S2S_TOKEN"])
        self.assertEqual(service["environment"]["SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN"],tokens["AI_PRODUCTION_S2S_TOKEN"])
        self.assertNotIn("ports", service)
        for key in tokens:
            failed = subprocess.run(command,env={**env,key:""},cwd=ROOT,capture_output=True)
            self.assertNotEqual(failed.returncode,0)
            self.assertIn(key,failed.stderr.decode())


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
