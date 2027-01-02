import unittest
from unittest.mock import Mock, patch
from scripts import release_host as h
from scripts.release_gateway import addresses, resolve_staging_ingress_env


class HostTests(unittest.TestCase):
    def test_postgres_role_provisioning_uses_separate_psql_meta_command_lines(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            version = h.Version.__new__(h.Version)
            version.root = Path(td)
            sql_path = version.root / 'scripts' / 'sql' / 'provision_postgres_roles.sql'
            sql_path.parent.mkdir(parents=True)
            sql_path.write_text('SELECT 1;\n', encoding='utf-8')
            version.config = {
                'services': {
                    'postgres': {
                        'environment': {
                            'POSTGRES_USER': 'servicedesk',
                            'POSTGRES_DB': 'servicedesk',
                        }
                    }
                }
            }

            with patch.object(
                version, '_database_credentials',
                return_value=('migrator-fixture', 'app-fixture'),
            ), patch.object(version, '_psql') as psql:
                version.provision_postgres_roles()

            supplied_sql = psql.call_args.args[2]
            self.assertEqual(
                supplied_sql.splitlines()[:2],
                [
                    "\\set migrator_password 'migrator-fixture'",
                    "\\set app_password 'app-fixture'",
                ],
            )
            self.assertNotIn('\\n', supplied_sql)

    def test_postgres_lockdown_preserves_extension_owned_functions(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        lockdown = (root / 'scripts' / 'sql' / 'lockdown_post_migrate.sql').read_text(
            encoding='utf-8'
        )
        verification = (root / 'scripts' / 'sql' / 'verify_postgres_roles.sql').read_text(
            encoding='utf-8'
        )

        self.assertNotIn(
            'REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC',
            lockdown,
        )
        self.assertIn(
            "p.proowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)",
            lockdown,
        )
        self.assertIn("dep.deptype = 'e'", verification)
        self.assertIn("acl.privilege_type = 'EXECUTE'", verification)
        self.assertIn(
            'GRANT EXECUTE ON FUNCTION %s TO servicedesk_app',
            lockdown,
        )

    def test_production_baseline_allows_only_registration_flag_drift_on_api(self):
        import json

        def make_version(actual_env):
            version = h.Version.__new__(h.Version)
            version.target = 'production'
            version.project = 'supportflow-production'
            image = 'ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'a' * 64
            version.config = {
                'networks': {
                    'ai-runtime': {'name': 'supportflow-production-ai-network'},
                },
                'services': {
                    'api-1': {
                        'image': image,
                        'environment': {
                            'Auth__Registration__Enabled': 'false',
                            'ASPNETCORE_ENVIRONMENT': 'Production',
                        },
                        'networks': {
                            'proxy-ingress': {'ipv4_address': '172.29.240.3'},
                        },
                    },
                },
            }
            container = {
                'Config': {
                    'Image': image,
                    'Labels': {
                        'com.docker.compose.project': 'supportflow-production',
                        'com.docker.compose.service': 'api-1',
                    },
                    'Env': [f'{key}={value}' for key, value in actual_env.items()],
                },
                'Image': 'sha256:' + 'b' * 64,
                'NetworkSettings': {
                    'Networks': {
                        'supportflow-production-ingress': {'IPAddress': '172.29.240.3'},
                        'supportflow-production-ai-network': {'IPAddress': '172.31.240.3'},
                    },
                },
                'State': {
                    'Status': 'running',
                    'Health': {'Status': 'healthy'},
                },
            }

            def run(*args, **kwargs):
                if args[:2] == ('docker', 'inspect'):
                    return json.dumps([container])
                if args[:3] == ('docker', 'image', 'inspect'):
                    return 'sha256:' + 'b' * 64
                raise AssertionError(args)

            version.run = Mock(side_effect=run)
            return version

        runtime_env = {
            'Auth__Registration__Enabled': 'true',
            'ASPNETCORE_ENVIRONMENT': 'Production',
        }
        version = make_version(runtime_env)

        with self.assertRaisesRegex(ValueError, 'Sai cấu hình container'):
            version.healthy('api-1')
        self.assertTrue(version.healthy('api-1', allow_registration_drift=True))

        runtime_env['ASPNETCORE_ENVIRONMENT'] = 'Development'
        version = make_version(runtime_env)
        with self.assertRaisesRegex(ValueError, 'Sai cấu hình container'):
            version.healthy('api-1', allow_registration_drift=True)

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

    def test_reusable_release_accepts_only_complete_exact_candidate(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'release'
            root.mkdir()
            payload = b'candidate-payload'
            digest = h.b.sha(payload)
            env = b'DEPLOY_ENV=production\n'
            file_name = 'deploy/compose.ai-ec2.yml'
            file_data = b'compose-content'
            meta = {'hashes': {file_name: h.b.sha(file_data)}}
            (root / 'deploy').mkdir()
            (root / file_name).write_bytes(file_data)
            (root / 'bundle.json').write_bytes(h.json.dumps(meta, sort_keys=True).encode())
            (root / 'payload.tar.gz').write_bytes(payload)
            (root / 'protected.env').write_bytes(env)
            (root / 'env.sha').write_text(h.b.sha(env), encoding='ascii')

            with patch.object(h.b, 'verify', return_value=meta):
                self.assertEqual(
                    h.verify_reusable_release(root, payload, digest, 'production-ai-runtime', env),
                    meta,
                )
                (root / file_name).write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'Release cũ đã thay đổi'):
                    h.verify_reusable_release(root, payload, digest, 'production-ai-runtime', env)

    def test_reusable_release_rejects_extra_files_and_symlinks(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'release'
            root.mkdir()
            (root / 'extra').write_text('unexpected', encoding='utf-8')
            with patch.object(h.b, 'verify', return_value={'hashes': {}}):
                with self.assertRaisesRegex(ValueError, 'Release cũ không đầy đủ'):
                    h.verify_reusable_release(root, b'payload', 'a' * 64, 'production-ai-runtime', b'env')

                (root / 'extra').unlink()
                outside = Path(td) / 'outside'
                outside.write_text('outside', encoding='utf-8')
                (root / 'link').symlink_to(outside)
                with self.assertRaisesRegex(ValueError, 'Release cũ chứa symlink'):
                    h.verify_reusable_release(root, b'payload', 'a' * 64, 'production-ai-runtime', b'env')

    def test_first_install_allows_unrelated_orphan_release_directories_without_mutating_them(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            releases = Path(td) / 'releases'
            releases.mkdir()
            orphan = releases / 'previous-failed-release'
            orphan_root = orphan / ('a' * 64)
            orphan_root.mkdir(parents=True)
            sentinel = orphan_root / 'preserve-me'
            sentinel.write_text('orphan evidence', encoding='utf-8')

            candidate = releases / 'new-candidate'
            candidate_root = candidate / ('b' * 64)

            self.assertTrue(h.first_install_release_layout_is_safe(
                releases, candidate, candidate_root
            ))
            self.assertEqual(sentinel.read_text(encoding='utf-8'), 'orphan evidence')
            self.assertFalse(candidate.exists())

    def test_first_install_allows_exact_candidate_directory_for_reuse(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            releases = Path(td) / 'releases'
            releases.mkdir()
            orphan = releases / 'previous-failed-release'
            orphan.mkdir()
            candidate = releases / 'candidate'
            candidate_root = candidate / ('b' * 64)
            candidate_root.mkdir(parents=True)

            self.assertTrue(h.first_install_release_layout_is_safe(
                releases, candidate, candidate_root
            ))

    def test_first_install_rejects_candidate_directory_with_unexpected_entries(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            releases = Path(td) / 'releases'
            releases.mkdir()
            candidate = releases / 'candidate'
            candidate.mkdir()
            candidate_root = candidate / ('b' * 64)
            candidate_root.mkdir()
            (candidate / 'unexpected').write_text('do not adopt', encoding='utf-8')

            self.assertFalse(h.first_install_release_layout_is_safe(
                releases, candidate, candidate_root
            ))

    def test_first_install_rejects_non_directory_or_symlink_release_entries(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            releases = Path(td) / 'releases'
            releases.mkdir()
            unexpected_file = releases / 'unexpected-file'
            unexpected_file.write_text('not a release directory', encoding='utf-8')
            candidate = releases / 'candidate'
            candidate_root = candidate / ('b' * 64)

            self.assertFalse(h.first_install_release_layout_is_safe(
                releases, candidate, candidate_root
            ))

            unexpected_file.unlink()
            outside = Path(td) / 'outside'
            outside.mkdir()
            (releases / 'release-link').symlink_to(outside, target_is_directory=True)
            self.assertFalse(h.first_install_release_layout_is_safe(
                releases, candidate, candidate_root
            ))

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
        version.compose("config", extra={"PGPASSWORD": "fixture-password"})
        extra = version.run.call_args.kwargs["extra"]
        self.assertEqual(extra["AI_RUNTIME_NETWORK_NAME"], "supportflow-staging-ai-network")
        self.assertEqual(extra["PGPASSWORD"], "fixture-password")

    def test_compose_config_failure_reports_all_missing_variable_names_sorted(self):
        command = h.Commands()
        command.end = h.time.monotonic() + 30
        error = h.subprocess.CalledProcessError(
            1,
            ('docker', 'compose', 'config', '--format', 'json'),
            stderr=(
                b'error while interpolating services.api-1.networks.proxy-ingress.ipv4_address: '
                b'required variable API_1_IPV4 is missing a value: fixture-secret-1\n'
                b'error while interpolating services.clamav.volumes.[].source: '
                b'required variable CLAMAV_CONFIG_PATH is missing a value: fixture-secret-2\n'
                b'error while interpolating services.api-2.networks.proxy-ingress.ipv4_address: '
                b'required variable API_2_IPV4 is missing a value: fixture-secret-3\n'
                b'error while interpolating services.api-1.networks.proxy-ingress.ipv4_address: '
                b'required variable API_1_IPV4 is missing a value: fixture-secret-dup\n'
            ),
        )
        with patch('scripts.release_host.subprocess.run', side_effect=error):
            with self.assertRaises(RuntimeError) as raised:
                command('docker', 'compose', 'config', '--format', 'json')
        message = str(raised.exception)
        self.assertIn('required variables API_1_IPV4, API_2_IPV4, CLAMAV_CONFIG_PATH are unset or empty', message)
        self.assertNotIn('fixture-secret', message)

    def test_compose_config_failure_lists_all_missing_vars_when_compose_fails_fast(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / 'deploy'
            proj.mkdir()
            (proj / '.env').write_text('API_1_IPV4=192.0.2.3\n', encoding='utf-8')
            compose_file = root / 'compose.yml'
            compose_file.write_text(
                '# ${IGNORED_COMMENT_VAR:?ignored}\n'
                'services:\n'
                '  app:\n'
                '    environment:\n'
                '      A: ${API_1_IPV4:?missing}\n'
                '      B: ${API_2_IPV4:?missing}\n'
                '      C: ${CLAMAV_CONFIG_PATH:?missing}\n'
                '      D: ${POSTGRES_PASSWORD:?missing}\n'
                '      E: ${SET_BY_EXTRA:?missing}\n'
                '      F: ${PRESENT_VALUE:?missing}\n'
                '      G: $${ESCAPED_LITERAL:?not-a-var}\n',
                encoding='utf-8',
            )
            env_file = root / 'protected.env'
            env_file.write_text(
                'POSTGRES_PASSWORD=""\n'
                'PRESENT_VALUE=placeholder-0000\n',
                encoding='utf-8',
            )
            command = h.Commands()
            command.end = h.time.monotonic() + 30
            error = h.subprocess.CalledProcessError(
                1,
                ('docker', 'compose', '--env-file', str(env_file), '-f', str(compose_file), 'config'),
                stderr=b'error while interpolating services.app.environment.C: required variable CLAMAV_CONFIG_PATH is missing a value: placeholder-0000',
            )
            with patch('scripts.release_host.subprocess.run', side_effect=error):
                with self.assertRaises(RuntimeError) as raised:
                    command(
                        'docker', 'compose', '--project-directory', str(proj),
                        '--env-file', str(env_file), '-f', str(compose_file),
                        'config', '--format', 'json',
                        extra={'SET_BY_EXTRA': 'ok'},
                    )
        message = str(raised.exception)
        self.assertIn(
            'required variables API_1_IPV4, API_2_IPV4, CLAMAV_CONFIG_PATH, POSTGRES_PASSWORD are unset or empty',
            message,
        )
        self.assertNotIn('IGNORED_COMMENT_VAR', message)
        self.assertNotIn('SET_BY_EXTRA', message)
        self.assertNotIn('PRESENT_VALUE', message)
        self.assertNotIn('ESCAPED_LITERAL', message)
        self.assertNotIn('placeholder-0000', message)

    def test_required_extensions_are_provisioned_with_bootstrap_role(self):
        version = object.__new__(h.Version)
        version.config = {'services': {'postgres': {'environment': {
            'POSTGRES_USER': 'bootstrap', 'POSTGRES_DB': 'servicedesk'
        }}}}
        version.compose = Mock()
        version.provision_required_extensions()
        self.assertEqual(version.compose.call_args_list, [
            unittest.mock.call(
                'exec', '-T', 'postgres', 'psql', '-U', 'bootstrap', '-d', 'servicedesk',
                '-v', 'ON_ERROR_STOP=1', '-c', 'CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;'
            ),
            unittest.mock.call(
                'exec', '-T', 'postgres', 'psql', '-U', 'bootstrap', '-d', 'servicedesk',
                '-v', 'ON_ERROR_STOP=1', '-c', 'CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public;'
            ),
        ])

    def test_required_extensions_rejects_missing_bootstrap_identity(self):
        version = object.__new__(h.Version)
        version.config = {'services': {'postgres': {'environment': {}}}}
        version.compose = Mock()
        with self.assertRaises(ValueError):
            version.provision_required_extensions()
        version.compose.assert_not_called()

    def test_isolated_release_compose_config_fixture_without_daemon(self):
        import base64, shutil, tempfile
        from pathlib import Path
        if not shutil.which('docker'):
            self.skipTest('docker CLI unavailable')
        compose_file = Path(__file__).resolve().parents[2] / 'deploy' / 'compose.release.yml'
        env_map = {
            'CLAMAV_CONFIG_PATH': '/etc/supportflow/clamav/clamd.conf',
            'POSTGRES_PASSWORD': 'fixture-not-a-secret',
            'MIGRATOR_DATABASE_CONNECTION_STRING': 'Host=postgres;Port=5432;Database=servicedesk;Username=fixture_mig;Password=fixture',
            'APP_DATABASE_CONNECTION_STRING': 'Host=postgres;Port=5432;Database=servicedesk;Username=fixture_app;Password=fixture',
            'API_1_IPV4': '192.0.2.3',
            'API_2_IPV4': '192.0.2.4',
            'REVERSE_PROXY_GATEWAY_IPV4': '192.0.2.2',
            'JWT_SECRET_KEY': 'fixture-jwt-not-a-real-secret-key-0123456789',
            'OTP_KEY': base64.b64encode(b'0' * 32).decode('ascii'),
            'SMTP_HOST': 'smtp.example.invalid',
            'SMTP_FROM_ADDRESS': 'noreply@example.invalid',
            'ALLOWED_ORIGIN': 'https://staging.example.invalid',
            'R2_ENDPOINT': 'https://example.invalid',
            'R2_ACCESS_KEY_ID': 'fixture-id',
            'R2_SECRET_ACCESS_KEY': 'fixture-key',
            'R2_BUCKET': 'fixture-bucket',
            'AI_S2S_BEARER_TOKEN': 'fixture-token-not-a-real-secret',
            'AI_ENABLED': 'true',
            'KNOWLEDGE_INDEX_ENABLED': 'true',
            'ASPNETCORE_ENVIRONMENT': 'Staging',
            'DOTNET_ENVIRONMENT': 'Staging',
        }
        images = [
            'API_IMAGE=ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'a' * 64,
            'WORKER_IMAGE=ghcr.io/supportflow-ai/servicedesk-worker@sha256:' + 'b' * 64,
            'DATABASE_IMAGE=ghcr.io/supportflow-ai/servicedesk-database@sha256:' + 'c' * 64,
        ]
        extra = {'DEPLOY_ENV': 'staging', 'AI_RUNTIME_NETWORK_NAME': 'supportflow-staging-ai-network'}

        def invoke(lines, dot_env=None):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                proj = root / 'deploy'
                proj.mkdir()
                if dot_env is not None:
                    (proj / '.env').write_text('\n'.join(dot_env) + '\n', encoding='utf-8')
                env_file = root / 'protected.env'
                img_file = root / 'images.env'
                env_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
                img_file.write_text('\n'.join(images) + '\n', encoding='utf-8')
                command = h.Commands()
                command.end = h.time.monotonic() + 30
                return command(
                    'docker', 'compose', '--project-name', 'supportflow-staging',
                    '--project-directory', str(proj),
                    '--env-file', str(env_file), '--env-file', str(img_file),
                    '-f', str(compose_file), 'config', '--format', 'json',
                    extra=extra,
                )

        rendered = h.json.loads(invoke([f'{k}={v}' for k, v in env_map.items()]))
        self.assertEqual(rendered['name'], 'supportflow-staging')
        self.assertEqual(rendered['networks']['ai-runtime']['name'], 'supportflow-staging-ai-network')
        self.assertEqual(rendered['services']['api-1']['networks']['proxy-ingress']['ipv4_address'], '192.0.2.3')
        self.assertEqual(rendered['services']['api-2']['networks']['proxy-ingress']['ipv4_address'], '192.0.2.4')
        self.assertEqual(rendered['services']['api-1']['environment']['ReverseProxy__KnownProxies__0'], '192.0.2.2')
        self.assertEqual(rendered['services']['api-1']['environment']['Ai__Enabled'], 'true')
        self.assertEqual(rendered['services']['api-1']['environment']['KnowledgeIndex__Enabled'], 'true')

        missing_api1 = [f'{k}={v}' for k, v in env_map.items() if k != 'API_1_IPV4']
        with self.assertRaisesRegex(RuntimeError, 'required variable API_1_IPV4 is unset or empty'):
            invoke(missing_api1)

        with self.assertRaisesRegex(RuntimeError, 'required variable API_1_IPV4 is unset or empty'):
            invoke(missing_api1, dot_env=['API_1_IPV4=192.0.2.3'])

        empty_api1 = [f'{k}={"" if k == "API_1_IPV4" else v}' for k, v in env_map.items()]
        with self.assertRaisesRegex(RuntimeError, 'required variable API_1_IPV4 is unset or empty'):
            invoke(empty_api1)

        missing_multi = [
            f'{k}={v}' for k, v in env_map.items()
            if k not in ('API_1_IPV4', 'API_2_IPV4', 'CLAMAV_CONFIG_PATH', 'POSTGRES_PASSWORD')
        ]
        with self.assertRaisesRegex(
            RuntimeError,
            'required variables API_1_IPV4, API_2_IPV4, CLAMAV_CONFIG_PATH, POSTGRES_PASSWORD are unset or empty',
        ):
            invoke(missing_multi)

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

    def test_first_install_adopts_only_exact_healthy_foundation(self):
        project = "supportflow-production"
        config = {
            "services": {
                "postgres": {
                    "image": "postgres@sha256:" + "a" * 64,
                    "networks": ["app"],
                    "volumes": [
                        {"type": "volume", "source": "postgres-data",
                         "target": "/var/lib/postgresql/data"},
                    ],
                },
                "clamav": {
                    "image": "clamav@sha256:" + "b" * 64,
                    "networks": ["scanner", "scanner-updates"],
                    "volumes": [
                        {"type": "volume", "source": "clamav-signatures",
                         "target": "/var/lib/clamav"},
                        {"type": "bind", "source": "/etc/supportflow/clamav/clamd.conf",
                         "target": "/etc/clamav/clamd.conf", "read_only": True},
                    ],
                },
            },
            "networks": {
                "app": {"name": project + "-network"},
                "scanner": {"name": project + "-scanner", "internal": True},
                "scanner-updates": {"name": project + "-scanner-updates"},
            },
            "volumes": {
                "postgres-data": {"name": project + "-postgres-data"},
                "clamav-signatures": {"name": project + "-clamav-signatures"},
                # Declared for API/Worker, but not mounted by foundation services yet.
                "dataprotection-keys": {"name": project + "-dataprotection-keys"},
            },
        }
        containers = []
        for service in h.FOUNDATION:
            image = config["services"][service]["image"]
            service_config = config["services"][service]
            networks_for_service = {
                config["networks"][name]["name"]: {}
                for name in service_config["networks"]
            }
            mounts = []
            for volume in service_config["volumes"]:
                if volume["type"] == "volume":
                    mounts.append({
                        "Destination": volume["target"], "Type": "volume",
                        "RW": not volume.get("read_only", False),
                        "Name": config["volumes"][volume["source"]]["name"],
                    })
                else:
                    mounts.append({
                        "Destination": volume["target"], "Type": "bind",
                        "RW": not volume.get("read_only", False),
                        "Source": volume["source"],
                    })
            containers.append({
                "Name": "/" + project + "-" + service + "-1",
                "Image": "sha256:" + ("1" if service == "postgres" else "2") * 64,
                "Config": {
                    "Image": image,
                    "Labels": {
                        "com.docker.compose.project": project,
                        "com.docker.compose.service": service,
                    },
                },
                "State": {"Status": "running", "Health": {"Status": "healthy"}},
                "NetworkSettings": {"Networks": networks_for_service},
                "Mounts": mounts,
            })
        networks = [
            {"Name": spec["name"], "Driver": "bridge",
             "Internal": bool(spec.get("internal", False)),
             "Labels": {"com.docker.compose.project": project,
                        "com.docker.compose.network": logical}}
            for logical, spec in config["networks"].items()
        ]
        volumes = [
            {"Name": config["volumes"][logical]["name"], "Driver": "local",
             "Labels": {"com.docker.compose.project": project,
                        "com.docker.compose.volume": logical}}
            for logical in ("postgres-data", "clamav-signatures")
        ]

        def run(*args):
            if args[:3] == ("docker", "ps", "-aq"):
                return "pg-id\nclam-id"
            if args[:2] == ("docker", "inspect"):
                return h.json.dumps([next(c for c in containers
                                          if c["Name"].lstrip("/") == (
                                              project + "-postgres-1" if args[2] == "pg-id"
                                              else project + "-clamav-1"))])
            if args[:4] == ("docker", "image", "inspect", "-f"):
                return "sha256:" + ("1" if "postgres@" in args[5] else "2") * 64
            if args[:4] == ("docker", "network", "ls", "-q"):
                return "app-id\nscanner-id\nupdates-id"
            if args[:3] == ("docker", "network", "inspect"):
                return h.json.dumps([{
                    "app-id": networks[0], "scanner-id": networks[1],
                    "updates-id": networks[2],
                }[args[3]]])
            if args[:4] == ("docker", "volume", "ls", "-q"):
                return "postgres-volume\nclamav-volume"
            if args[:3] == ("docker", "volume", "inspect"):
                return h.json.dumps([{
                    "postgres-volume": volumes[0], "clamav-volume": volumes[1],
                }[args[3]]])
            raise AssertionError(args)

        version = Mock(project=project, config=config)
        h.validate_first_install_foundation(version, run)

    def test_first_install_rejects_unexpected_project_container(self):
        version = Mock(project="supportflow-production", config={})
        def run(*args):
            if args[:3] == ("docker", "ps", "-aq"):
                return "unexpected-id"
            if args[:2] == ("docker", "inspect"):
                return h.json.dumps([{"Name": "/supportflow-production-api-1-1"}])
            raise AssertionError(args)
        with self.assertRaisesRegex(ValueError, "Unexpected containers"):
            h.validate_first_install_foundation(version, run)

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

    def test_compare_foundation_allows_additive_dataprotection_volume_only(self):
        old = Mock()
        old.target = "staging"
        new = Mock()
        new.target = "staging"
        old.config = {
            "networks": {
                "app": {"name": "supportflow-staging-network"},
                "ai-runtime": {"name": "supportflow-staging-ai-network", "external": True},
            },
            "volumes": {"postgres-data": {"name": "supportflow-staging-postgres-data"}},
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        new.config = {
            "networks": {
                "app": {"name": "supportflow-staging-network"},
                "ai-runtime": {"name": "supportflow-staging-ai-network", "external": True},
            },
            "volumes": {
                "postgres-data": {"name": "supportflow-staging-postgres-data"},
                "dataprotection-keys": {"name": "supportflow-staging-dataprotection-keys"},
            },
            "services": {"postgres": {"image": "db"}, "clamav": {"image": "clamav"}},
        }
        old.healthy.return_value = True
        h.compare_foundation(old, new)
        new.config["volumes"]["dataprotection-keys"]["name"] = "supportflow-production-dataprotection-keys"
        with self.assertRaises(ValueError):
            h.compare_foundation(old, new)
        new.config["volumes"]["dataprotection-keys"] = {
            "name": "supportflow-staging-dataprotection-keys",
            "external": True,
        }
        with self.assertRaises(ValueError):
            h.compare_foundation(old, new)
        new.config["volumes"]["dataprotection-keys"] = {"name": "supportflow-staging-dataprotection-keys"}
        new.config["volumes"]["unexpected"] = {"name": "supportflow-staging-unexpected"}
        with self.assertRaises(ValueError):
            h.compare_foundation(old, new)

    def test_validate_allowed_origin_rejects_malformed_and_accepts_strict_origins(self):
        valid = (
            "https://app.example.invalid",
            "http://localhost:5173",
            "https://app.example.invalid:8443",
            "http://[::1]:5173",
        )
        for origin in valid:
            with self.subTest(valid_origin=origin):
                self.assertEqual(h.validate_allowed_origin(origin), origin)

        invalid = (
            "",
            "https://frontend.example.invalid/path?x=1#frag/",
            "https://a.example/",
            "https://*.a.example",
            "*",
            "ftp://a.example",
            " https://a.example ",
            "https://a.example, https://b.example",
            "https://user:pass@a.example",
            "https://a.example?",
            "https://a.example#",
            "https://a.example\u00a0",
        )
        for origin in invalid:
            with self.subTest(invalid_origin=origin):
                with self.assertRaises(ValueError) as ctx:
                    h.validate_allowed_origin(origin)
                self.assertNotIn("user:pass", str(ctx.exception))

    def test_ensure_dataprotection_volume_owner_rejects_traversal_symlinks_and_bad_metadata(self):
        import json
        import os
        import stat
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        if os.name == "nt":
            self.skipTest("POSIX O_NOFOLLOW/fchown/fchmod required")

        target = "staging"
        vol_name = f"supportflow-{target}-dataprotection-keys"
        base_labels = {
            "com.docker.compose.project": f"supportflow-{target}",
            "com.docker.compose.volume": "dataprotection-keys",
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            volumes_base = root / "volumes"
            valid_data = volumes_base / vol_name / "_data"
            valid_data.mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            link_parent = volumes_base / "link-parent"
            link_parent.symlink_to(outside, target_is_directory=True)
            sym_data = link_parent / "_data"
            sym_data.mkdir()

            def mk_run(info):
                def _run(*args):
                    if args[:3] == ("docker", "volume", "inspect"):
                        return json.dumps([info])
                    raise AssertionError(f"Unexpected command: {args}")
                return _run

            valid_info = {
                "Name": vol_name,
                "Driver": "local",
                "Options": None,
                "Labels": base_labels,
                "Mountpoint": str(valid_data),
            }

            # (a) traversal attempt
            traversal = dict(valid_info, Mountpoint=f"{volumes_base}/../../../../tmp/escape")
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(traversal), volumes_base=volumes_base)

            # (b) ancestor symlink
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(dict(valid_info, Mountpoint=str(sym_data))), volumes_base=volumes_base)

            # (b2) ancestor symlink in volumes_base itself (R4-INFRA-01)
            alias = root / "alias"
            alias.symlink_to(root / "real-base-target", target_is_directory=True)
            real_base_volumes = root / "real-base-target" / "volumes"
            alias_data = real_base_volumes / vol_name / "_data"
            alias_data.mkdir(parents=True)
            alias_volumes_base = alias / "volumes"
            alias_mp = alias_volumes_base / vol_name / "_data"
            with patch("os.fchown") as mock_fchown, patch("os.fchmod") as mock_fchmod:
                with self.assertRaises(ValueError):
                    h.ensure_dataprotection_volume_owner(
                        target,
                        mk_run(dict(valid_info, Mountpoint=str(alias_mp))),
                        volumes_base=alias_volumes_base,
                    )
                mock_fchown.assert_not_called()
                mock_fchmod.assert_not_called()

            # (c) wrong Driver or non-empty Options
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(dict(valid_info, Driver="nfs")), volumes_base=volumes_base)
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(dict(valid_info, Options={"type": "tmpfs"})), volumes_base=volumes_base)

            # (d) wrong volume name / not _data
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(dict(valid_info, Name="other-vol")), volumes_base=volumes_base)
            with self.assertRaises(ValueError):
                h.ensure_dataprotection_volume_owner(target, mk_run(dict(valid_info, Mountpoint=str(volumes_base / vol_name))), volumes_base=volumes_base)

            # (e) valid local volume mountpoint succeeds with fchown(1654, 1654) and fchmod(0700)
            with patch("os.fchown") as mock_fchown, patch("os.fchmod") as mock_fchmod:
                h.ensure_dataprotection_volume_owner(target, mk_run(valid_info), volumes_base=volumes_base)
                mock_fchown.assert_called_once()
                self.assertEqual(mock_fchown.call_args.args[1:], (1654, 1654))
                mock_fchmod.assert_called_once()
                self.assertEqual(mock_fchmod.call_args.args[1], 0o700)
                self.assertTrue(stat.S_ISDIR(os.stat(valid_data).st_mode))

    def test_ipam(self):
        self.assertEqual(addresses({'Subnet':'172.29.240.0/28','IPRange':'172.29.240.8/29'}),
                         ['172.29.240.2','172.29.240.3','172.29.240.4'])
        with self.assertRaises(ValueError):
            addresses({'Subnet':'172.29.240.0/28','IPRange':'172.29.240.0/29'})

    def test_resolve_staging_ingress_env_verifies_ephemeral_and_rollback_cases(self):
        import tempfile
        from pathlib import Path

        def net_payload(containers=None):
            if containers is None:
                containers = {
                    'gw': {'Name': 'supportflow-gateway-gateway-1', 'IPv4Address': '192.0.2.2/28'},
                    'a1': {'Name': 'supportflow-staging-api-1-1', 'IPv4Address': '192.0.2.3/28'},
                    'a2': {'Name': 'supportflow-staging-api-2-1', 'IPv4Address': '192.0.2.4/28'},
                }
            return h.json.dumps([
                {
                    'IPAM': {'Config': [{'Subnet': '192.0.2.0/28', 'IPRange': '192.0.2.8/29'}]},
                    'Containers': containers,
                }
            ])

        def container_payload(name, ip, project='supportflow-staging', service=None):
            labels = {}
            if service:
                labels = {'com.docker.compose.project': project, 'com.docker.compose.service': service}
            return h.json.dumps([
                {
                    'Name': '/' + name,
                    'Config': {'Labels': labels},
                    'NetworkSettings': {'Networks': {'supportflow-staging-ingress': {'IPAddress': ip}}},
                }
            ])

        with tempfile.TemporaryDirectory() as td:
            pool = Path(td) / 'staging.inc'
            pool.write_text('server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n', encoding='utf-8')
            env_missing_api1 = (
                b'REVERSE_PROXY_GATEWAY_IPV4=192.0.2.2\n'
                b'API_2_IPV4=192.0.2.4\n'
                b'CLAMAV_CONFIG_PATH=/etc/supportflow/clamav/clamd.conf\n'
            )

            def live_runner(*args):
                if args[:3] == ('docker', 'network', 'inspect'):
                    return net_payload()
                name = args[2]
                if name == 'supportflow-gateway-gateway-1':
                    return container_payload(name, '192.0.2.2')
                if name == 'supportflow-staging-api-1-1':
                    return container_payload(name, '192.0.2.3', service='api-1')
                if name == 'supportflow-staging-api-2-1':
                    return container_payload(name, '192.0.2.4', service='api-2')
                raise AssertionError(f'unexpected call: {args!r}')

            overrides, verified = resolve_staging_ingress_env(
                env_missing_api1, live_runner, pool_path=pool
            )
            self.assertEqual(overrides, {'API_1_IPV4': '192.0.2.3'})
            self.assertEqual(
                verified,
                {
                    'REVERSE_PROXY_GATEWAY_IPV4': '192.0.2.2',
                    'API_1_IPV4': '192.0.2.3',
                    'API_2_IPV4': '192.0.2.4',
                },
            )

            # Conflict in existing env file must fail closed without printing IP or CIDR.
            env_conflict = b'API_1_IPV4=192.0.2.9\nAPI_2_IPV4=192.0.2.4\nREVERSE_PROXY_GATEWAY_IPV4=192.0.2.2\n'
            with self.assertRaises(ValueError) as raised:
                resolve_staging_ingress_env(env_conflict, live_runner, pool_path=pool)
            self.assertIn('API_1_IPV4', str(raised.exception))
            self.assertNotIn('192.0.2.', str(raised.exception))
            self.assertNotIn('/28', str(raised.exception))

            # Wrong Compose project label must fail closed.
            def wrong_label_runner(*args):
                if args[:3] == ('docker', 'network', 'inspect'):
                    return net_payload()
                name = args[2]
                if name == 'supportflow-staging-api-1-1':
                    return container_payload(name, '192.0.2.3', project='supportflow-production', service='api-1')
                return live_runner(*args)

            with self.assertRaises(ValueError) as raised:
                resolve_staging_ingress_env(env_missing_api1, wrong_label_runner, pool_path=pool)
            self.assertIn('API_1_IPV4', str(raised.exception))
            self.assertNotIn('192.0.2.', str(raised.exception))

            # Pool mismatch must fail closed.
            bad_pool = Path(td) / 'bad.inc'
            bad_pool.write_text('server 192.0.2.9:8080;\nserver 192.0.2.4:8080;\n', encoding='utf-8')
            with self.assertRaises(ValueError) as raised:
                resolve_staging_ingress_env(env_missing_api1, live_runner, pool_path=bad_pool)
            self.assertNotIn('192.0.2.', str(raised.exception))

            # Rollback with missing old api-1 container succeeds ONLY with verified source (cache or pool).
            pool_only_api2 = Path(td) / 'rolling.inc'
            pool_only_api2.write_text('server 192.0.2.4:8080;\n', encoding='utf-8')

            def missing_api1_runner(*args):
                if args[:3] == ('docker', 'network', 'inspect'):
                    return net_payload({
                        'gw': {'Name': 'supportflow-gateway-gateway-1', 'IPv4Address': '192.0.2.2/28'},
                        'a2': {'Name': 'supportflow-staging-api-2-1', 'IPv4Address': '192.0.2.4/28'},
                    })
                name = args[2]
                if name == 'supportflow-staging-api-1-1':
                    raise h.subprocess.CalledProcessError(1, args, stderr=b'No such object')
                return live_runner(*args)

            rollback_overrides, _ = resolve_staging_ingress_env(
                env_missing_api1,
                missing_api1_runner,
                pool_path=pool_only_api2,
                allow_missing_api_containers=True,
                verified_cache=verified,
            )
            self.assertEqual(rollback_overrides, {'API_1_IPV4': '192.0.2.3'})

            # Without cache or pool entry for missing api-1, fail closed.
            with self.assertRaises(ValueError) as raised:
                resolve_staging_ingress_env(
                    env_missing_api1,
                    missing_api1_runner,
                    pool_path=pool_only_api2,
                    allow_missing_api_containers=True,
                    verified_cache=None,
                )
            self.assertIn('API_1_IPV4', str(raised.exception))
            self.assertNotIn('192.0.2.', str(raised.exception))

            # First install with missing ingress keys refuses to guess.
            with self.assertRaises(ValueError) as raised:
                resolve_staging_ingress_env(
                    env_missing_api1, live_runner, pool_path=pool, has_baseline=False
                )
            self.assertIn('API_1_IPV4', str(raised.exception))
            self.assertNotIn('192.0.2.', str(raised.exception))

    def test_version_compose_passes_verified_staging_ingress_ephemerally(self):
        version = object.__new__(h.Version)
        version.project = 'supportflow-staging'
        version.target = 'staging'
        version.ai_network = 'supportflow-staging-ai-network'
        version.extra_env = {'API_1_IPV4': '192.0.2.3'}
        version.env = h.Path('/tmp/protected.env')
        version.root = h.Path('/tmp/release')
        version.file = h.Path('/tmp/compose.yml')
        version.run = Mock(return_value='{}')
        version.compose('config')
        extra = version.run.call_args.kwargs['extra']
        self.assertEqual(extra['API_1_IPV4'], '192.0.2.3')
        self.assertEqual(extra['DEPLOY_ENV'], 'staging')

        # Production rejects ephemeral ingress overrides.
        with self.assertRaises(ValueError):
            h.Version(
                h.Path('/tmp/release'), 'production', '0' * 64, Mock(),
                extra_env={'API_1_IPV4': '192.0.2.3'},
            )

    def test_ephemeral_api1_ipv4_renders_compose_config_without_modifying_env_file(self):
        import base64, shutil, tempfile
        from pathlib import Path
        if not shutil.which('docker'):
            self.skipTest('docker CLI unavailable')
        compose_file = Path(__file__).resolve().parents[2] / 'deploy' / 'compose.release.yml'
        env_map = {
            'CLAMAV_CONFIG_PATH': '/etc/supportflow/clamav/clamd.conf',
            'POSTGRES_PASSWORD': 'fixture-not-a-secret',
            'MIGRATOR_DATABASE_CONNECTION_STRING': 'Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=fixture',
            'APP_DATABASE_CONNECTION_STRING': 'Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_app;Password=fixture',
            'API_2_IPV4': '192.0.2.4',
            'REVERSE_PROXY_GATEWAY_IPV4': '192.0.2.2',
            'JWT_SECRET_KEY': 'fixture-jwt-not-a-real-secret-key-0123456789',
            'OTP_KEY': base64.b64encode(b'0' * 32).decode('ascii'),
            'SMTP_HOST': 'smtp.example.invalid',
            'SMTP_FROM_ADDRESS': 'noreply@example.invalid',
            'ALLOWED_ORIGIN': 'https://staging.example.invalid',
            'R2_ENDPOINT': 'https://example.invalid',
            'R2_ACCESS_KEY_ID': 'fixture-id',
            'R2_SECRET_ACCESS_KEY': 'fixture-key',
            'R2_BUCKET': 'fixture-bucket',
            'AI_S2S_BEARER_TOKEN': 'fixture-token-not-a-real-secret',
            'AI_ENABLED': 'true',
            'KNOWLEDGE_INDEX_ENABLED': 'true',
            'ASPNETCORE_ENVIRONMENT': 'Staging',
            'DOTNET_ENVIRONMENT': 'Staging',
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            proj = root / 'deploy'
            proj.mkdir()
            env_file = root / 'protected.env'
            img_file = root / 'images.env'
            original_env = '\n'.join(f'{k}={v}' for k, v in env_map.items()) + '\n'
            env_file.write_text(original_env, encoding='utf-8')
            img_file.write_text(
                '\n'.join([
                    'API_IMAGE=ghcr.io/supportflow-ai/servicedesk-api@sha256:' + 'a' * 64,
                    'WORKER_IMAGE=ghcr.io/supportflow-ai/servicedesk-worker@sha256:' + 'b' * 64,
                    'DATABASE_IMAGE=ghcr.io/supportflow-ai/servicedesk-database@sha256:' + 'c' * 64,
                ]) + '\n',
                encoding='utf-8',
            )
            command = h.Commands()
            command.end = h.time.monotonic() + 30
            rendered = h.json.loads(command(
                'docker', 'compose', '--project-name', 'supportflow-staging',
                '--project-directory', str(proj),
                '--env-file', str(env_file), '--env-file', str(img_file),
                '-f', str(compose_file), 'config', '--format', 'json',
                extra={
                    'DEPLOY_ENV': 'staging',
                    'AI_RUNTIME_NETWORK_NAME': 'supportflow-staging-ai-network',
                    'API_1_IPV4': '192.0.2.3',
                },
            ))
            self.assertEqual(
                rendered['services']['api-1']['networks']['proxy-ingress']['ipv4_address'],
                '192.0.2.3',
            )
            self.assertEqual(env_file.read_text(encoding='utf-8'), original_env)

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

    def test_production_ai_runtime_requires_separate_caller_and_profile_tokens_and_network(self):
        ref = 'ghcr.io/supportflow-ai/ai-service@sha256:' + 'a' * 64
        container = {
            'Config': {
                'Image': ref,
                'Env': [
                    'SUPPORTFLOW_AI_ENVIRONMENT=production',
                    'SUPPORTFLOW_AI_AUTH_ENABLED=true',
                    'SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=rule',
                    'SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER=rule',
                    'SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER=ml',
                    'SUPPORTFLOW_AI_EMBEDDING_PROVIDER=local-e5',
                    'SUPPORTFLOW_AI_SERVICE_TOKEN=' + 'p' * 48,
                    'SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN=' + 'q' * 48,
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
        self.assertEqual(h.production_ai(run, None, 'p' * 48), ref)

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
            'SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER=rule'
        ])
        run = Mock(side_effect=[h.json.dumps([bad]), 'sha256:container'])
        with self.assertRaises(ValueError):
            h.production_ai(run, {'images': {'ai-service': ref}})


    def test_connection_string_password_parser_handles_plain_and_quoted_values(self):
        self.assertEqual(
            h.Version._connection_value(
                "Host=postgres;Username=servicedesk_app;Password=app-secret;Database=servicedesk",
                "Password",
            ),
            "app-secret",
        )
        self.assertEqual(
            h.Version._connection_value('Password="contains;separator";Host=postgres', "Password"),
            "contains;separator",
        )
        self.assertEqual(
            h.Version._connection_value("Password='quoted value';Host=postgres", "Password"),
            "quoted value",
        )

    def test_connection_string_password_parser_fails_closed_when_missing(self):
        with self.assertRaisesRegex(ValueError, "Missing Password"):
            h.Version._connection_value("Host=postgres;Username=servicedesk_app", "Password")

    def test_bootstrap_admin_is_skipped_when_exactly_one_admin_already_exists(self):
        version = object.__new__(h.Version)
        version.config = {"services": {"postgres": {"environment": {"POSTGRES_USER": "servicedesk"}}}}
        version._psql = Mock(return_value="1\n")
        version.run = Mock(side_effect=AssertionError("Secrets Manager must not be called"))
        version.compose = Mock(side_effect=AssertionError("Bootstrap must not run"))
        version._bootstrap_admin_if_missing("servicedesk")
        version.run.assert_not_called()
        version.compose.assert_not_called()

    def test_bootstrap_admin_retrieves_secret_only_when_admin_is_missing(self):
        version = object.__new__(h.Version)
        version.config = {"services": {"postgres": {"environment": {"POSTGRES_USER": "servicedesk"}}}}
        version._psql = Mock(return_value="0\n")
        version.run = Mock(return_value='{"email":"admin@example.invalid","password":"test-only-password-123456"}')
        version.compose = Mock(return_value="")
        version._bootstrap_admin_if_missing("servicedesk")
        version.run.assert_called_once()
        args = version.compose.call_args
        self.assertEqual(args.args[-2:], ("migration", "bootstrap-admin"))
        self.assertEqual(
            args.kwargs["extra"],
            {
                "BootstrapAdmin__Email": "admin@example.invalid",
                "BootstrapAdmin__Password": "test-only-password-123456",
            },
        )
        self.assertNotIn("test-only-password-123456", " ".join(args.args))

    def test_bootstrap_admin_rejects_multiple_existing_admins_without_fetching_secret(self):
        version = object.__new__(h.Version)
        version.config = {"services": {"postgres": {"environment": {"POSTGRES_USER": "servicedesk"}}}}
        version._psql = Mock(return_value="2\n")
        version.run = Mock(side_effect=AssertionError("Must fail before secret retrieval"))
        with self.assertRaisesRegex(ValueError, "found 2"):
            version._bootstrap_admin_if_missing("servicedesk")
        version.run.assert_not_called()

    def test_psql_uses_stdin_for_sql_and_environment_for_password(self):
        version = object.__new__(h.Version)
        version.compose = Mock(return_value="ok")
        version._psql("servicedesk_app", "servicedesk", "SELECT 1;", password="test-secret")
        args = version.compose.call_args
        self.assertIn("-e", args.args)
        self.assertEqual(args.kwargs["extra"], {"PGPASSWORD": "test-secret"})
        self.assertEqual(args.kwargs["input_data"], b"SELECT 1;")
        self.assertNotIn("test-secret", " ".join(args.args))


    def test_abandoned_preparing_first_install_is_reconciled_only_when_db_is_empty(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "production"
            owner = [
                "supportflow-ai/supportflow-ai-infra",
                "production-backend-deploy.yml",
                "production",
                53154271597,
                1,
            ]
            job = state / "runs" / h.b.sha(json.dumps(owner).encode())
            job.mkdir(parents=True)
            pending = state / "pending.json"
            pending.write_text(json.dumps({
                "owner": owner,
                "id": "prd-first-install",
                "phase": "preparing",
                "baseline": None,
                "before": None,
                "after": None,
            }), encoding="utf-8")
            postgres = {
                "State": {"Status": "running", "Health": {"Status": "healthy"}},
                "Config": {"Env": ["POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"]},
            }
            clamav = {"State": {"Status": "running", "Health": {"Status": "healthy"}}}
            run = Mock(side_effect=[
                "supportflow-production-postgres-1\nsupportflow-production-clamav-1\nsupportflow-production-ai-runtime-ai-service-1\n",
                json.dumps([postgres]),
                json.dumps([clamav]),
                json.dumps([postgres]),
                "empty\n",
            ])
            ready = root / "production.ready"
            self.assertTrue(h.recover_abandoned_first_install_pending(
                "production", state, run, gateway_ready=ready
            ))
            self.assertFalse(pending.exists())
            result = json.loads((job / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["phase"], "restored")
            self.assertEqual(result["action"], "verified-no-backend-mutation")

    def test_abandoned_preparing_first_install_reconciles_exact_known_migrations(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "production"
            owner = [
                "supportflow-ai/supportflow-ai-infra",
                "production-backend-deploy.yml",
                "production",
                53182507143,
                1,
            ]
            job = state / "runs" / h.b.sha(json.dumps(owner).encode())
            job.mkdir(parents=True)
            pending = state / "pending.json"
            pending.write_text(json.dumps({
                "owner": owner, "phase": "preparing", "baseline": None,
                "before": None, "after": None,
            }), encoding="utf-8")
            postgres = {
                "State": {"Status": "running", "Health": {"Status": "healthy"}},
                "Config": {"Env": ["POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"]},
            }
            clamav = {"State": {"Status": "running", "Health": {"Status": "healthy"}}}
            migration_history = "\n".join(h.PRODUCTION_SCHEMA_MIGRATIONS) + "\n"
            run = Mock(side_effect=[
                "supportflow-production-postgres-1\nsupportflow-production-clamav-1\n",
                json.dumps([postgres]), json.dumps([clamav]), json.dumps([postgres]),
                migration_history,
            ])

            self.assertTrue(h.recover_abandoned_first_install_pending(
                "production", state, run, gateway_ready=root / "production.ready"
            ))
            self.assertFalse(pending.exists())
            result = json.loads((job / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["phase"], "reconciled")
            self.assertEqual(
                result["action"],
                "verified-known-schema-no-backend-activation",
            )

    def test_abandoned_pending_is_preserved_when_database_is_not_empty(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "production"
            owner = [
                "supportflow-ai/supportflow-ai-infra",
                "production-backend-deploy.yml",
                "production",
                53154271597,
                1,
            ]
            job = state / "runs" / h.b.sha(json.dumps(owner).encode())
            job.mkdir(parents=True)
            pending = state / "pending.json"
            pending.write_text(json.dumps({
                "owner": owner, "phase": "preparing", "baseline": None,
                "before": None, "after": None,
            }), encoding="utf-8")
            postgres = {
                "State": {"Status": "running", "Health": {"Status": "healthy"}},
                "Config": {"Env": ["POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"]},
            }
            clamav = {"State": {"Status": "running", "Health": {"Status": "healthy"}}}
            run = Mock(side_effect=[
                "supportflow-production-postgres-1\nsupportflow-production-clamav-1\n",
                json.dumps([postgres]), json.dumps([clamav]), json.dumps([postgres]),
                "not-empty\n",
            ])
            with self.assertRaisesRegex(ValueError, "migration history does not match"):
                h.recover_abandoned_first_install_pending(
                    "production", state, run, gateway_ready=root / "production.ready"
                )
            self.assertTrue(pending.exists())
            self.assertFalse((job / "result.json").exists())
