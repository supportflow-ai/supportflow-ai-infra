import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from scripts.inspect_legacy_baseline import PROJECTS, inspect, parse_images


def image(key, name, digest):
    return f"{key}=ghcr.io/supportflow-ai/{name}@sha256:{digest * 64}\n"


class IndependentRuntimeInventoryTests(unittest.TestCase):
    def test_backend_inventory_requires_backend_image_keys_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "images.env"
            path.write_text(
                image("API_IMAGE", "servicedesk-api", "a")
                + image("WORKER_IMAGE", "servicedesk-worker", "b")
                + image("DATABASE_IMAGE", "servicedesk-database", "c"),
                encoding="utf-8",
            )
            values = parse_images(path, PROJECTS["staging"]["required_images"])
            self.assertEqual(set(values), {"API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE"})

    def test_ai_inventory_requires_only_ai_image_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "images.env"
            path.write_text(image("AI_IMAGE", "ai-service", "e"), encoding="utf-8")
            values = parse_images(path, PROJECTS["staging-ai-runtime"]["required_images"])
            self.assertEqual(set(values), {"AI_IMAGE"})

    def test_inventory_is_read_only_and_reports_missing_pointer(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging-ai-runtime"
            state.mkdir()
            (state / "current-images.env").write_text(
                image("AI_IMAGE", "ai-service", "e"), encoding="utf-8"
            )
            runner = Mock(side_effect=FileNotFoundError("docker unavailable in unit test"))
            report = inspect("staging-ai-runtime", directory, runner)
            self.assertFalse(report["live_inventory_valid"])
            self.assertFalse(report["current_pointer_present"])
            self.assertFalse(report["mutation_performed"])
            self.assertEqual(
                report["compose_project"], "supportflow-staging-ai-runtime"
            )
            self.assertFalse((state / "current.json").exists())

    def test_ai_runtime_uses_its_independent_current_release_pointer(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging-ai-runtime"
            release_id = "stg-123-1"
            digest = "f" * 64
            ref = "ghcr.io/supportflow-ai/ai-service@sha256:" + "e" * 64
            release = state / "releases" / release_id / digest
            release.mkdir(parents=True)
            (release / "release.json").write_text(json.dumps({
                "releaseId": release_id, "images": {"ai-service": ref}
            }), encoding="utf-8")
            (state / "current.json").write_text(json.dumps({
                "id": release_id, "sha256": digest, "ai": ref
            }), encoding="utf-8")
            container = {
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-staging-ai-runtime",
                        "com.docker.compose.service": "ai-service",
                        "com.docker.compose.project.config_files": "/opt/deploy/compose.ai-staging-ec2.yml",
                        "com.docker.compose.project.working_dir": "/opt/deploy",
                    },
                    "Image": ref,
                },
                "Image": "sha256:image-id",
                "State": {"Status": "running", "StartedAt": "2026-12-21T00:00:00Z",
                          "Health": {"Status": "healthy"}},
            }
            image_info = {"Id": "sha256:image-id", "RepoDigests": [ref]}
            runner = Mock(side_effect=[
                Mock(stdout=json.dumps([container])),
                Mock(stdout=json.dumps([image_info])),
            ])

            report = inspect("staging-ai-runtime", directory, runner)

            self.assertTrue(report["current_pointer_present"])
            self.assertTrue(report["current_pointer_valid"])
            self.assertTrue(report["live_inventory_valid"])
            self.assertEqual(report["container_errors"], [])
            self.assertEqual(report["project_images_present"], ["AI_IMAGE"])
            self.assertTrue(report["containers"][0]["image_verified"])
            self.assertFalse(report["adoption_authorized"])
            self.assertFalse(report["mutation_performed"])
            self.assertFalse((state / "current-images.env").exists())

    def test_managed_backend_pointer_manifest_overrides_stale_legacy_images_file(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging"
            release_id = "baseline-stg-123-1"
            digest = "f" * 64
            api = "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "a" * 64
            worker = "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "b" * 64
            database = "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "c" * 64
            old_api = "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "d" * 64
            old_worker = "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "e" * 64
            old_database = "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "1" * 64
            state.mkdir(parents=True)
            (state / "current-images.env").write_text(
                f"API_IMAGE={old_api}\\nWORKER_IMAGE={old_worker}\\nDATABASE_IMAGE={old_database}\\n",
                encoding="utf-8",
            )
            release = state / "releases" / release_id / digest
            release.mkdir(parents=True)
            (release / "release.json").write_text(json.dumps({
                "releaseId": release_id,
                "images": {
                    "servicedesk-api": api,
                    "servicedesk-worker": worker,
                    "servicedesk-database": database,
                },
            }), encoding="utf-8")
            (state / "current.json").write_text(json.dumps({
                "id": release_id,
                "sha256": digest,
                "web": {"state": "READY", "id": "dpl_example", "sha": "2" * 40},
            }), encoding="utf-8")

            side_effects = []
            for name, (service, image_key) in PROJECTS["staging"]["containers"].items():
                image = {"API_IMAGE": api, "WORKER_IMAGE": worker}.get(image_key)
                image_id = "sha256:" + service.replace("-", "")
                container = {
                    "Config": {
                        "Labels": {
                            "com.docker.compose.project": "supportflow-staging",
                            "com.docker.compose.service": service,
                            "com.docker.compose.project.config_files": "/opt/deploy/compose.release.yml",
                            "com.docker.compose.project.working_dir": "/opt/deploy",
                        },
                        "Image": image or "postgres:16",
                    },
                    "Image": image_id,
                    "State": {"Status": "running", "StartedAt": "2026-12-29T00:00:00Z",
                              "Health": {"Status": "healthy"}},
                }
                side_effects.append(Mock(stdout=json.dumps([container])))
                if image:
                    side_effects.append(Mock(stdout=json.dumps([{
                        "Id": image_id, "RepoDigests": [image],
                    }])))
            runner = Mock(side_effect=side_effects)

            report = inspect("staging", directory, runner)

            self.assertTrue(report["live_inventory_valid"])
            self.assertEqual(report["image_inventory_source"], "release-manifest")
            self.assertTrue(report["web_metadata_present"])
            self.assertFalse(report["inventory_adoption_candidate"])
            self.assertTrue(all(item["image_verified"] for item in report["containers"]))
            self.assertEqual(report["containers"][0]["image"], api)
            self.assertEqual(report["containers"][2]["image"], worker)

    def test_missing_image_inventory_is_reported_not_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            report = inspect("staging", directory, Mock(side_effect=FileNotFoundError("docker unavailable in unit test")) )
            self.assertFalse(report["live_inventory_valid"])
            self.assertIn("current-images.env", report["container_errors"][0]["scope"])

    def test_release_history_is_compact_and_reports_total_count(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging-ai-runtime"
            releases = state / "releases"
            releases.mkdir(parents=True)
            for index in range(12):
                release = releases / f"release-{index:02d}"
                release.mkdir()
                (release / "large-manifest.json").write_text("x" * 1000, encoding="utf-8")

            runner = Mock(side_effect=FileNotFoundError("docker unavailable in unit test"))
            report = inspect("staging-ai-runtime", directory, runner)
            self.assertEqual(report["legacy_release_count"], 12)
            self.assertEqual(
                report["legacy_release_ids_sample"],
                [f"release-{index:02d}" for index in range(2, 12)],
            )
            self.assertTrue(report["legacy_release_sample_truncated"])
            self.assertFalse(report["adoption_authorized"])
            self.assertNotIn("legacy_releases", report)
            self.assertFalse(report["mutation_performed"])


    def test_live_ai_image_is_observed_when_project_manifest_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging-ai-runtime"
            state.mkdir()
            ref = "ghcr.io/supportflow-ai/ai-service@sha256:" + "e" * 64
            container = {
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-staging-ai-runtime",
                        "com.docker.compose.service": "ai-service",
                        "com.docker.compose.project.config_files": "/opt/deploy/compose.ai-staging-ec2.yml",
                        "com.docker.compose.project.working_dir": "/opt/deploy",
                    },
                    "Image": ref,
                },
                "Image": "sha256:image-id",
                "State": {"Status": "running", "StartedAt": "2026-12-21T00:00:00Z",
                          "Health": {"Status": "healthy"}},
            }
            image_info = {"Id": "sha256:image-id", "RepoDigests": [ref]}
            runner = Mock(side_effect=[
                Mock(stdout=json.dumps([container])),
                Mock(stdout=json.dumps([image_info])),
            ])
            report = inspect("staging-ai-runtime", directory, runner)
            self.assertTrue(report["runtime_observation_valid"])
            self.assertFalse(report["release_manifest_valid"])
            self.assertFalse(report["live_inventory_valid"])
            self.assertEqual(report["containers"][0]["image_source"], "live-container-observation")
            self.assertTrue(report["containers"][0]["image_verified"])
            self.assertFalse(report["inventory_adoption_candidate"])
            self.assertFalse(report["adoption_authorized"])
            self.assertFalse(report["mutation_performed"])

    def test_web_image_alone_never_proves_backend_web_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging"
            state.mkdir()
            (state / "current-images.env").write_text(
                image("API_IMAGE", "servicedesk-api", "a")
                + image("WORKER_IMAGE", "servicedesk-worker", "b")
                + image("DATABASE_IMAGE", "servicedesk-database", "c")
                + image("WEB_IMAGE", "ai-it-service-desk-web", "d"),
                encoding="utf-8",
            )
            report = inspect("staging", directory, Mock(
                side_effect=FileNotFoundError("docker unavailable in unit test")
            ))
            self.assertFalse(report["web_metadata_present"])
            self.assertIn("Backend adoption requires independently verified Web/Vercel deployment metadata",
                          report["adoption_blockers"])
            self.assertFalse(report["inventory_adoption_candidate"])
            self.assertFalse(report["adoption_authorized"])

    def test_container_must_match_project_service_and_pinned_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "staging-ai-runtime"
            state.mkdir()
            ref = "ghcr.io/supportflow-ai/ai-service@sha256:" + "e" * 64
            (state / "current-images.env").write_text(f"AI_IMAGE={ref}\n", encoding="utf-8")
            container = {
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-staging-ai-runtime",
                        "com.docker.compose.service": "ai-service",
                        "com.docker.compose.project.config_files": "/opt/deploy/compose.ai-staging-ec2.yml",
                        "com.docker.compose.project.working_dir": "/opt/deploy",
                    },
                    "Image": ref,
                },
                "Image": "sha256:image-id",
                "State": {"Status": "running", "StartedAt": "2026-12-21T00:00:00Z",
                          "Health": {"Status": "healthy"}},
            }
            image_info = {"Id": "sha256:image-id", "RepoDigests": [ref]}
            runner = Mock(side_effect=[
                Mock(stdout=json.dumps([container])),
                Mock(stdout=json.dumps([image_info])),
            ])
            report = inspect("staging-ai-runtime", directory, runner)
            self.assertEqual(report["container_errors"], [])
            self.assertTrue(report["containers"][0]["image_verified"])
            self.assertFalse(report["current_pointer_present"])

            wrong = json.loads(json.dumps(container))
            wrong["Config"]["Labels"]["com.docker.compose.project"] = "other"
            runner = Mock(return_value=Mock(stdout=json.dumps([wrong])))
            report = inspect("staging-ai-runtime", directory, runner)
            self.assertEqual(report["container_errors"][0]["container"],
                             "supportflow-staging-ai-runtime-ai-service-1")
            self.assertFalse(report["live_inventory_valid"])


if __name__ == "__main__":
    unittest.main()
