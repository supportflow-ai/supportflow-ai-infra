import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from scripts.inspect_legacy_baseline import inspect, parse_images


def images():
    return "\n".join(
        f"{key}=ghcr.io/supportflow-ai/{name}@sha256:{digest * 64}"
        for key, name, digest in [
            ("API_IMAGE", "servicedesk-api", "a"),
            ("WORKER_IMAGE", "servicedesk-worker", "b"),
            ("DATABASE_IMAGE", "servicedesk-database", "c"),
            ("WEB_IMAGE", "servicedesk-web", "d"),
            ("AI_IMAGE", "ai-service", "e"),
        ]
    ) + "\n"


class LegacyBaselineInventoryTests(unittest.TestCase):
    def test_images_env_requires_exact_immutable_digest_set(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "images.env"
            path.write_text(images(), encoding="utf-8")
            self.assertEqual(set(parse_images(path)), {
                "API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "WEB_IMAGE", "AI_IMAGE"
            })
            path.write_text(images() + "API_IMAGE=mutable:latest\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_images(path)
            path.write_text(images().replace("@sha256:", ":").replace("a" * 64, "latest"), encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_images(path)

    def test_inventory_is_read_only_and_reports_missing_pointer(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging"
            (state / "releases" / "old-release").mkdir(parents=True)
            (state / "current-images.env").write_text(images(), encoding="utf-8")
            (state / "releases" / "old-release" / "images.env").write_text(images(), encoding="utf-8")
            runner = Mock(side_effect=FileNotFoundError("docker unavailable in unit test"))
            report = inspect("staging", directory, runner)
            self.assertFalse(report["adoption_ready"])
            self.assertFalse(report["current_pointer_present"])
            self.assertFalse(report["mutation_performed"])
            self.assertEqual(report["legacy_releases"][0]["id"], "old-release")
            self.assertFalse((state / "current.json").exists())

    def test_missing_current_images_is_a_hard_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "current-images.env"):
                inspect("ai-runtime", directory, Mock())

    def test_live_container_must_match_compose_identity_and_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "ai-runtime"
            state.mkdir()
            (state / "current-images.env").write_text(images(), encoding="utf-8")
            image = "ghcr.io/supportflow-ai/ai-service@sha256:" + "e" * 64
            container = {
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-ai-runtime",
                        "com.docker.compose.service": "ai-service",
                        "com.docker.compose.project.config_files": "/opt/deploy/compose.ai.yml",
                        "com.docker.compose.project.working_dir": "/opt/deploy",
                    },
                    "Image": image,
                },
                "Image": "sha256:image-id",
                "State": {"Status": "running", "StartedAt": "2026-12-21T00:00:00Z",
                          "Health": {"Status": "healthy"}},
            }
            image_info = {"Id": "sha256:image-id", "RepoDigests": [image]}
            runner = Mock(side_effect=[
                Mock(stdout=json.dumps([container])),
                Mock(stdout=json.dumps([image_info])),
            ])
            report = inspect("ai-runtime", directory, runner)
            self.assertEqual(report["container_errors"], [])
            self.assertEqual(report["containers"][0]["image"], image)
            self.assertFalse(report["adoption_ready"])

            wrong = json.loads(json.dumps(container))
            wrong["Config"]["Labels"]["com.docker.compose.project"] = "other"
            runner = Mock(return_value=Mock(stdout=json.dumps([wrong])))
            report = inspect("ai-runtime", directory, runner)
            self.assertEqual(report["container_errors"][0]["container"],
                             "supportflow-ai-runtime-ai-service-1")
            self.assertFalse(report["adoption_ready"])


if __name__ == "__main__":
    unittest.main()
