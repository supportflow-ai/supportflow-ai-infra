import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from scripts import release_bundle as b


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'release.tar.gz'
        self.manifest = {'releaseId': 'B', 'images': {
            key: f'ghcr.io/supportflow-ai/{key}@sha256:' + 'b'*64 for key in b.IMAGES}}

    def test_round_trip_and_corruption(self):
        for project in b.PROJECTS:
            data = b.package(self.manifest, project, 'a'*40)
            self.assertEqual(data, b.package(self.manifest, project, 'a'*40))
            self.assertEqual(b.verify(data, b.sha(data), project)['infra_sha'], 'a'*40)
            with self.assertRaises(ValueError):
                b.verify(data, '0'*64, project)
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                files = {m.name:archive.extractfile(m).read() for m in archive}
            for name in ['scripts/release_host.py', b.compose(project)]:
                for modified in [{**files, name: files[name]+b'x'},
                                 {k:v for k,v in files.items() if k!=name},
                                 {**files,'../secret':b'x'}]:
                    corrupt = b.archive(modified)
                    with self.assertRaises(ValueError):
                        b.verify(corrupt, b.sha(corrupt), project)

    def test_compose_uses_chosen_bundle_despite_exported_images(self):
        from scripts import release_host as h
        from unittest.mock import patch
        import os
        for target in b.PROJECTS:
            source = b.ROOT/'deploy'/('.env.production-ai-runtime.example' if target=='production-ai-runtime' else 'ai-staging-runtime.env.example' if target=='staging-ai-runtime' else 'example.env')
            env = source.read_bytes()
            if target=='production-ai-runtime':
                env = (
                    b'AI_PRODUCTION_S2S_TOKEN=' + b'b'*64 + b'\n'
                    + b'AI_PRODUCTION_PROFILE_TOKEN=' + b'c'*64 + b'\n'
                    + b'AI_PRODUCTION_CLASSIFIER_PROVIDER=rule\n'
                    + b'AI_PRODUCTION_PROFILE_CLASSIFIER_PROVIDER=ml\n'
                    + b'AI_CLASSIFIER_MAX_CONCURRENCY=2\n'
                    + b'AI_CLASSIFIER_MAX_QUEUE=16\n'
                    + b'AI_CLASSIFIER_QUEUE_TIMEOUT_S=3\n'
                    + b'AI_EMBEDDING_CACHE_REVISION=prd-test-1\n'
                )
            for letter in ('a','b'):
                manifest = dict(self.manifest, releaseId=letter, images={
                    k:v.split('@')[0]+'@sha256:'+letter*64 for k,v in self.manifest['images'].items()})
                data = b.package(manifest,target,'a'*40)
                root = self.path.parent/(target+letter)
                b.verify(data,b.sha(data),target,root)
                (root/'payload.tar.gz').write_bytes(data)
                (root/'protected.env').write_bytes(env)
                (root/'env.sha').write_text(b.sha(env))
                with patch.object(h,'BASE',b.ROOT), patch.dict(os.environ,
                        {v:self.manifest['images'][k] for k,v in b.IMAGES.items()}):
                    version = h.Version(root,target,b.sha(data),h.Commands())
                    self.assertTrue(version.image('ai-service' if target in ('production-ai-runtime','staging-ai-runtime') else 'api-1').endswith(letter*64))

    def test_staging_ai_runtime_accepts_component_only_manifest(self):
        manifest = {'releaseId': 'AI-only', 'images': {
            'ai-service': 'ghcr.io/supportflow-ai/ai-service@sha256:' + 'c'*64}}
        data = b.package(manifest, 'staging-ai-runtime', 'a'*40)
        meta = b.verify(data, b.sha(data), 'staging-ai-runtime')
        self.assertEqual(meta['project'], 'staging-ai-runtime')
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            files = {m.name: archive.extractfile(m).read() for m in archive}
        self.assertIn(b'AI_IMAGE=ghcr.io/supportflow-ai/ai-service@sha256:', files['images.env'])
        self.assertNotIn(b'API_IMAGE=', files['images.env'])
        with self.assertRaises(ValueError):
            b.package(manifest, 'staging', 'a'*40)

    def test_historical_ai_bundle_with_full_image_manifest_is_previous_release_only(self):
        data = b.package(self.manifest, 'staging-ai-runtime', 'a'*40)
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
            files = {m.name: archive.extractfile(m).read() for m in archive}

        # Historical AI bundles were packaged before AI runtime isolation and
        # carried all five image references in images.env.
        lines = []
        for name, key in b.IMAGES.items():
            lines.append(f"{key}={self.manifest['images'][name]}\n")
        files['images.env'] = ''.join(lines).encode()
        meta = json.loads(files['bundle.json'])
        meta['hashes'] = {
            name: b.sha(payload)
            for name, payload in files.items()
            if name != 'bundle.json'
        }
        files['bundle.json'] = json.dumps(meta, sort_keys=True).encode()
        historical = b.archive(files)
        digest = b.sha(historical)

        # New candidates remain strict: only the AI image is accepted.
        with self.assertRaisesRegex(ValueError, 'Sai image'):
            b.verify(historical, digest, 'staging-ai-runtime')

        # A previous release can be verified with the explicit compatibility
        # path, while archive digest and every embedded file hash remain checked.
        verified = b.verify(
            historical,
            digest,
            'staging-ai-runtime',
            allow_legacy_images=True,
        )
        self.assertEqual(verified['project'], 'staging-ai-runtime')

    def test_foreign_image(self):
        self.manifest['images']['ai-service'] = 'other:latest'
        with self.assertRaises(ValueError):
            b.package(self.manifest, 'production-ai-runtime', 'a'*40)
