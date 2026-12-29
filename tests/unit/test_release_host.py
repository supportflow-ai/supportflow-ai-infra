import unittest
from unittest.mock import Mock, patch
from scripts import release_host as h
from scripts.release_gateway import addresses


class HostTests(unittest.TestCase):
    def test_no_shell_overrides(self):
        with patch.dict(h.os.environ, {'API_IMAGE':'B','AI_IMAGE':'B','POSTGRES_PASSWORD':'B'}):
            self.assertFalse(set(h.environment()) & {'API_IMAGE','AI_IMAGE','POSTGRES_PASSWORD'})

    def test_staging_backend_duplicate_source_is_rejected(self):
        source = 'a' * 40
        images = {'servicedesk-api': 'ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'b' * 64}
        previous = {'sources': {'ai-it-service-desk': source}, 'images': images}
        candidate = {'sources': {'ai-it-service-desk': source}, 'images': images}
        with self.assertRaisesRegex(ValueError, 'duplicate Staging dispatch'):
            h.require_new_backend_source('staging', previous, candidate)

    def test_legacy_adopted_baseline_allows_first_backend_sha_then_blocks_rerun(self):
        source = 'a' * 40
        images = {
            'servicedesk-api': 'ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'b' * 64,
            'servicedesk-worker': 'ghcr.io/supportflow-ai/servicedesk-worker@sha256:' + 'c' * 64,
            'servicedesk-database': 'ghcr.io/supportflow-ai/servicedesk-database@sha256:' + 'd' * 64,
        }
        adopted_manifest = {'releaseId': 'baseline-stg-1-1', 'images': images}
        candidate = {'sources': {'ai-it-service-desk': source}, 'images': images}

        h.require_new_backend_source('staging', adopted_manifest, candidate)
        with self.assertRaisesRegex(ValueError, 'duplicate Staging dispatch'):
            h.require_new_backend_source('staging', candidate, candidate)

    def test_staging_backend_same_source_cannot_change_immutable_images(self):
        source = 'a' * 40
        previous = {
            'sources': {'ai-it-service-desk': source},
            'images': {'servicedesk-api': 'ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'b' * 64},
        }
        candidate = {
            'sources': {'ai-it-service-desk': source},
            'images': {'servicedesk-api': 'ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'c' * 64},
        }
        with self.assertRaisesRegex(ValueError, 'different immutable images'):
            h.require_new_backend_source('staging', previous, candidate)

    def test_backend_source_guard_is_staging_only_and_requires_full_sha(self):
        candidate = {'sources': {'ai-it-service-desk': 'a' * 40}, 'images': {}}
        h.require_new_backend_source('production', candidate, candidate)
        with self.assertRaisesRegex(ValueError, 'exact source SHA'):
            h.require_new_backend_source(
                'staging', None, {'sources': {'ai-it-service-desk': 'short'}, 'images': {}}
            )

    def test_compose_config_failure_reports_safe_missing_variable_name(self):
        command = h.Commands()
        command.end = h.time.monotonic() + 30
        error = h.subprocess.CalledProcessError(
            1,
            ('docker', 'compose', 'config', '--format', 'json'),
            stderr=b'required variable SMTP_PASSWORD is missing a value: fixture-secret-value',
        )
        with patch('scripts.release_host.subprocess.run', side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                command('docker', 'compose', 'config', '--format', 'json')
        message = str(raised.exception)
        self.assertIn('SMTP_PASSWORD', message)
        self.assertIn('stderr sha256', message)
        self.assertNotIn('fixture-secret-value', message)

    def test_compose_config_failure_withholds_unclassified_stderr(self):
        command = h.Commands()
        command.end = h.time.monotonic() + 30
        error = h.subprocess.CalledProcessError(
            1,
            ('docker', 'compose', 'config', '--format', 'json'),
            stderr=b'compose parser rejected fixture-secret-value',
        )
        with patch('scripts.release_host.subprocess.run', side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                command('docker', 'compose', 'config', '--format', 'json')
        message = str(raised.exception)
        self.assertIn('stderr withheld', message)
        self.assertNotIn('fixture-secret-value', message)

    def test_non_compose_command_failure_keeps_original_exception(self):
        command = h.Commands()
        command.end = h.time.monotonic() + 30
        error = h.subprocess.CalledProcessError(1, ('docker', 'pull', 'fixture-image'))
        with patch('scripts.release_host.subprocess.run', side_effect=error):
            with self.assertRaises(h.subprocess.CalledProcessError):
                command('docker', 'pull', 'fixture-image')

    def test_backend_compose_uses_release_scoped_ai_network_for_forward_and_rollback(self):
        version = object.__new__(h.Version)
        version.project = "supportflow-staging"
        version.target = "staging"
        version.ai_network = "supportflow-ai-network"
        version.env = h.Path("/tmp/protected.env")
        version.root = h.Path("/tmp/release")
        version.file = h.Path("/tmp/compose.yml")
        version.run = Mock(return_value="{}")
        version.compose("config")
        extra = version.run.call_args.kwargs["extra"]
        self.assertEqual(extra["AI_RUNTIME_NETWORK_NAME"], "supportflow-ai-network")

        version.ai_network = "supportflow-staging-ai-network"
        version.compose("config")
        extra = version.run.call_args.kwargs["extra"]
        self.assertEqual(extra["AI_RUNTIME_NETWORK_NAME"], "supportflow-staging-ai-network")

    def test_pgvector_extension_is_provisioned_with_bootstrap_role(self):
        version = object.__new__(h.Version)
        version.config = {'services': {'postgres': {'environment': {
            'POSTGRES_USER': 'bootstrap', 'POSTGRES_DB': 'servicedesk'
        }}}}
        version.compose = Mock()
        version.provision_vector_extension()
        version.compose.assert_called_once_with(
            'exec', '-T', 'postgres', 'psql', '-U', 'bootstrap', '-d', 'servicedesk',
            '-v', 'ON_ERROR_STOP=1', '-c', 'CREATE EXTENSION IF NOT EXISTS vector;'
        )

    def test_pgvector_provisioning_rejects_missing_bootstrap_identity(self):
        version = object.__new__(h.Version)
        version.config = {'services': {'postgres': {'environment': {}}}}
        version.compose = Mock()
        with self.assertRaises(ValueError):
            version.provision_vector_extension()
        version.compose.assert_not_called()

    def test_staging_ai_runtime_requires_immutable_image_and_private_network(self):
        ref = 'ghcr.io/supportflow-ai/ai-service@sha256:' + 'a' * 64
        container = {
            'Config': {
                'Image': ref,
                'Env': [
                    'SUPPORTFLOW_AI_ENVIRONMENT=staging',
                    'SUPPORTFLOW_AI_AUTH_ENABLED=true',
                    'SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER=ml',
                    'SUPPORTFLOW_AI_EMBEDDING_PROVIDER=local-e5',
                    'SUPPORTFLOW_AI_SERVICE_TOKEN=' + 'x' * 48,
                ],
                'Labels': {
                    'com.docker.compose.project': 'supportflow-staging-ai-runtime',
                    'com.docker.compose.service': 'ai-service',
                },
            },
            'Image': 'sha256:container',
            'HostConfig': {'PortBindings': None},
            'State': {'Health': {'Status': 'healthy'}},
            'NetworkSettings': {'Networks': {'supportflow-staging-ai-network': {'IPAddress': '172.31.0.2'}}},
            'Mounts': [{
                'Destination': '/opt/models',
                'Type': 'volume',
                'RW': False,
                'Name': 'supportflow-staging-ai-embedding-cache-local-e5-v1',
            }],
        }
        run = Mock(side_effect=[h.json.dumps([container]), 'sha256:container'])
        h.staging_ai(run, {'images': {'ai-service': ref}})
        run.assert_any_call('docker', 'inspect', 'supportflow-staging-ai-runtime-ai-service-1')
        bad = dict(container)
        bad['NetworkSettings'] = {'Networks': {'supportflow-ai-network': {}}}
        run = Mock(side_effect=[h.json.dumps([bad]), 'sha256:container'])
        with self.assertRaises(ValueError):
            h.staging_ai(run, {'images': {'ai-service': ref}})

    def test_backend_staging_rollout_allows_only_ai_network_cutover(self):
        old = Mock()
        old.target = "staging"
        new = Mock()
        new.target = "staging"
        old.config = {
            "networks": {
                "app": {"name": "supportflow-staging-network"},
                "ai-runtime": {"name": "supportflow-ai-network", "external": True},
            },
            "volumes": {"db": {"name": "supportflow-staging-db"}},
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        new.config = {
            "networks": {
                "app": {"name": "supportflow-staging-network"},
                "ai-runtime": {"name": "supportflow-staging-ai-network", "external": True},
            },
            "volumes": {"db": {"name": "supportflow-staging-db"}},
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        old.healthy.return_value = True
        h.compare_foundation(old, new)
        new.config["networks"]["app"]["name"] = "unexpected"
        with self.assertRaises(ValueError):
            h.compare_foundation(old, new)

    def test_backend_production_rollout_allows_only_production_ai_network_cutover(self):
        old = Mock()
        old.target = "production"
        new = Mock()
        new.target = "production"
        old.config = {
            "networks": {
                "app": {"name": "supportflow-production-network"},
                "ai-runtime": {"name": "supportflow-ai-network", "external": True},
            },
            "volumes": {"db": {"name": "supportflow-production-db"}},
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        new.config = {
            "networks": {
                "app": {"name": "supportflow-production-network"},
                "ai-runtime": {"name": "supportflow-production-ai-network", "external": True},
            },
            "volumes": {"db": {"name": "supportflow-production-db"}},
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        old.healthy.return_value = True
        h.compare_foundation(old, new)
        new.config["networks"]["ai-runtime"]["name"] = "supportflow-staging-ai-network"
        with self.assertRaises(ValueError):
            h.compare_foundation(old, new)

    def test_ipam(self):
        self.assertEqual(addresses({'Subnet':'172.29.240.0/28','IPRange':'172.29.240.8/29'}),
                         ['172.29.240.2','172.29.240.3','172.29.240.4'])
        with self.assertRaises(ValueError):
            addresses({'Subnet':'172.29.240.0/28','IPRange':'172.29.240.0/29'})

    def test_rollback_order(self):
        for failed in ['api-1','api-2','worker']:
            calls = []
            def change(version, service):
                calls.append((version, service))
                if version == 'B' and service == failed:
                    raise ValueError()
            with self.assertRaises(ValueError):
                h.roll('A','B',h.SERVICES,change,Mock(),Mock())
            prefix = list(h.SERVICES[:h.SERVICES.index(failed)+1])
            self.assertEqual(calls, [('B',s) for s in prefix]+[('A',s) for s in reversed(prefix)])

    def test_new_stack_without_ack_stops_writers(self):
        gateway, version = Mock(), Mock()
        h.stop_first_install(Mock(),version,gateway)
        gateway.ready.unlink.assert_called_once_with(missing_ok=True)
        version.compose.assert_called_once_with("stop","worker","api-1","api-2")
        gateway.route.assert_called_once_with(())

    def test_foundation_identity(self):
        config = dict(networks={"n":dict(name="db-net")},volumes={"data":dict(name="pg")},
                      services={"postgres":dict(networks={"n":{}},volumes=[
                          dict(target="/db",source="data",type="volume")])})
        mount = dict(Type="volume",Name="pg",Destination="/db",RW=True)
        c = dict(NetworkSettings=dict(Networks={"db-net":{}}),Mounts=[mount])
        h.verify_storage(config,"postgres",c)
        for key,value in [("Name","other"),("RW",False)]:
            with patch.dict(mount,{key:value}), self.assertRaises(ValueError):
                h.verify_storage(config,"postgres",c)
        with self.assertRaises(ValueError):
            h.verify_storage(config,"postgres",dict(c, NetworkSettings=dict(Networks={})))

    def test_worker_requires_recent_event_from_current_container(self):
        version = object.__new__(h.Version)
        version.project = "test"
        version.target = "staging"
        version.config = dict(networks={"ai-runtime": {"name": "supportflow-staging-ai-network"}},
                              services=dict(worker=dict(image="digest")))
        container = dict(Id="new",Image="id",State=dict(Status="running",StartedAt="2026-01-01T00:00:00Z"),
                         Config=dict(Image="digest",Env=[],Labels={"com.docker.compose.project":"test",
                                                                  "com.docker.compose.service":"worker"}),
                         NetworkSettings={"Networks": {"supportflow-staging-ai-network": {}}})
        for msg,ok in [("",False),("SLA sweep Failure:",False),("SLA sweep NoWork:",True)]:
            version.run = Mock(side_effect=[h.json.dumps([container]),"id",msg])
            with patch.object(h.time,"time",return_value=1900000000.0):
                self.assertEqual(version.healthy("worker"),ok)
                version.run.assert_called_with("docker","logs","--since","1899999580.0","new")

    def test_worker_timeout(self):
        for success in (True,False):
            now = [0]
            def sleep(n):
                now[0] += n
            with patch.object(h.time,'monotonic',lambda:now[0]), patch.object(h.time,'sleep',sleep):
                probe = lambda: success and now[0] >= 240
                if success:
                    h.wait(probe,420)
                    self.assertEqual(now[0],240)
                else:
                    with self.assertRaises(TimeoutError):
                        h.wait(probe,420)
                    self.assertEqual(now[0],420)

    def test_production_ai_runtime_requires_production_only_token_and_network(self):
        ref = 'ghcr.io/supportflow-ai/ai-service@sha256:' + 'a' * 64
        container = {
            'Config': {
                'Image': ref,
                'Env': [
                    'SUPPORTFLOW_AI_ENVIRONMENT=production',
                    'SUPPORTFLOW_AI_AUTH_ENABLED=true',
                    'SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER=rule',
                    'SUPPORTFLOW_AI_EMBEDDING_PROVIDER=local-e5',
                    'SUPPORTFLOW_AI_SERVICE_TOKEN=' + 'p' * 48,
                ],
                'Labels': {
                    'com.docker.compose.project': 'supportflow-production-ai-runtime',
                    'com.docker.compose.service': 'ai-service',
                },
            },
            'Image': 'sha256:container',
            'HostConfig': {'PortBindings': None},
            'State': {'Health': {'Status': 'healthy'}},
            'NetworkSettings': {'Networks': {'supportflow-production-ai-network': {'IPAddress': '172.31.1.2'}}},
            'Mounts': [{
                'Destination': '/opt/models',
                'Type': 'volume',
                'RW': False,
                'Name': 'supportflow-production-ai-embedding-cache-prd-test-1',
            }],
        }
        run = Mock(side_effect=[h.json.dumps([container]), 'sha256:container'])
        self.assertEqual(h.production_ai(run, None), ref)
        run.assert_any_call('docker', 'inspect', 'supportflow-production-ai-runtime-ai-service-1')

        run = Mock(side_effect=[h.json.dumps([container]), 'sha256:container'])
        with self.assertRaises(ValueError):
            h.production_ai(run, None, 'different-production-token')

        bad = dict(container)
        bad['NetworkSettings'] = {'Networks': {'supportflow-staging-ai-network': {}}}
        run = Mock(side_effect=[h.json.dumps([bad]), 'sha256:container'])
        with self.assertRaises(ValueError):
            h.production_ai(run, {'images': {'ai-service': ref}})

        bad = dict(container)
        bad['Config'] = dict(container['Config'], Env=container['Config']['Env'] + [
            'SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER=ml'
        ])
        run = Mock(side_effect=[h.json.dumps([bad]), 'sha256:container'])
        with self.assertRaises(ValueError):
            h.production_ai(run, {'images': {'ai-service': ref}})
