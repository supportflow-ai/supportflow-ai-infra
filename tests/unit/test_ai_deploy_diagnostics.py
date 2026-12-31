from pathlib import Path
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import ai_deploy_diagnostics as diag


class AiDeployDiagnosticsTests(unittest.TestCase):
    def _synthetic_secrets(self):
        return {
            "bearer": "syn" + "BearerVal_" + "A" * 24,
            "basic": "syn" + "BasicVal_" + "B" * 20,
            "prod_s2s": "syn" + "_p_s2s_" + "C" * 32,
            "stg_s2s": "syn" + "_s_s2s_" + "D" * 32,
            "db_pw": "syn" + "_db_pw_" + "E" * 16,
            "aws_key": "AK" + "IA" + "0123456789ABCDEF",
            "gh_tok": "gh" + "p_" + "Z" * 36,
            "jwt": "ey" + "JhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTYifQ." + "sig" + "X" * 20,
            "cookie": "session_id=" + "K" * 28,
            "sig": "AmzSig" + "Q" * 24,
        }

    def test_redacts_all_sensitive_patterns_and_preserves_stage_errors(self):
        s = self._synthetic_secrets()
        digest = "sha256:" + "f" * 64
        sample = "\n".join([
            "\x1b[31merror: preflight failed\x1b[0m",
            f"Compose config failed for image ghcr.io/supportflow-ai/ai-service@{digest}",
            "healthcheck timeout after 120s",
            f"https://storage.example.invalid/blob.tar.gz?X-Amz-Signature={s['sig']}&expires=60",
            "Connecting to 10.0.1.25:8000, 172.16.4.9, 172.31.255.10, 192.168.1.44",
            f"Authorization: Bearer {s['bearer']}",
            f"Proxy-Authorization: Basic {s['basic']}",
            f"AI_PRODUCTION_S2S_TOKEN={s['prod_s2s']}",
            f"AI_STAGING_S2S_TOKEN={s['stg_s2s']}",
            f"DATABASE_URL=postgres://appuser:{s['db_pw']}@10.24.8.15:5432/servicedesk",
            f"Cookie: {s['cookie']}",
            f"Set-Cookie: {s['cookie']}; HttpOnly",
            f"aws_id={s['aws_key']}",
            f"token_hint={s['gh_tok']}",
            f"jwt={s['jwt']}",
        ])

        redacted = diag.redact_deploy_log(sample)

        for label, value in s.items():
            with self.subTest(secret=label):
                self.assertNotIn(value, redacted)
        for private_ip in ("10.24.8.15", "10.0.1.25", "172.16.4.9", "172.31.255.10", "192.168.1.44"):
            with self.subTest(private_ip=private_ip):
                self.assertNotIn(private_ip, redacted)
        self.assertNotIn("\x1b[31m", redacted)
        self.assertNotIn("X-Amz-Signature=", redacted)
        self.assertIn("preflight failed", redacted)
        self.assertIn("Compose config failed", redacted)
        self.assertIn("healthcheck timeout after 120s", redacted)
        self.assertIn(digest, redacted)
        self.assertIn("[REDACTED]", redacted)

    def test_enforces_line_and_char_limits_keeping_tail(self):
        lines = [f"step {i:03d}: " + ("m" * 60) for i in range(1, 80)]
        lines.append("FINAL_ERROR: healthcheck timeout")
        redacted = diag.redact_deploy_log("\n".join(lines), max_lines=40, max_chars=1200)
        self.assertLessEqual(len(redacted.splitlines()), 40)
        self.assertLessEqual(len(redacted), 1200)
        self.assertIn("FINAL_ERROR: healthcheck timeout", redacted)
        self.assertNotIn("step 001:", redacted)

    def test_embedded_redactor_script_matches_module_behavior(self):
        s = self._synthetic_secrets()
        script = diag.embedded_redactor_python()
        compile(script, "<embedded-redactor>", "exec")
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "deploy.log"
            log_path.write_text(
                "preflight failed\n"
                f"Authorization: Bearer {s['bearer']}\n"
                f"AI_STAGING_S2S_TOKEN={s['stg_s2s']}\n"
                "host=192.168.10.5\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, "-c", script, str(log_path)],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertNotIn(s["bearer"], result.stdout)
            self.assertNotIn(s["stg_s2s"], result.stdout)
            self.assertNotIn("192.168.10.5", result.stdout)
            self.assertIn("preflight failed", result.stdout)

    def test_diagnostic_module_stays_environment_neutral(self):
        source = (ROOT / "scripts/ai_deploy_diagnostics.py").read_text(encoding="utf-8")
        self.assertNotIn("production", source.lower())

    def test_redacts_adversarial_escaped_multiline_hyphenated_uri_and_ips(self):
        escaped_tail = "LEAKED-QUOTED-TAIL"
        multiline_second = "second-secret-value"
        api_key_val = "syn-api-key-value-9988"
        internal_tok = "syn-internal-tok-7766"
        uri_pw_tail = "sswordTail"
        sample = "\r\n".join([
            "Compose config failed for image",
            "healthcheck timeout after 90s",
            f"postgres://user:p@{uri_pw_tail}@db.private/db",
            "IMDS 169.254.169.254 and link-local 169.254.20.11",
            "IPv6 fd00::abcd and fe80::1 and [2001:db8::42]:8000",
            f'TOKEN="abc\\"{escaped_tail}"',
            "TOKEN=first-secret",
            multiline_second,
            'TOKEN="open-line-1',
            'still-open\\"line-2',
            'closing-line-3"',
            f"TO\x1b[31mKEN\x1b[0m=ansi-split-secret",
            f"X-Api-Key: {api_key_val}",
            f"X-Internal-Token: {internal_tok}",
        ])

        redacted = diag.redact_deploy_log(sample)

        for leaked in (
            escaped_tail,
            "first-secret",
            multiline_second,
            "open-line-1",
            "still-open",
            "closing-line-3",
            "ansi-split-secret",
            api_key_val,
            internal_tok,
            uri_pw_tail,
            "169.254.169.254",
            "169.254.20.11",
            "fd00::abcd",
            "fe80::1",
            "2001:db8::42",
        ):
            with self.subTest(leaked=leaked):
                self.assertNotIn(leaked, redacted)

        self.assertIn("Compose config failed for image", redacted)
        self.assertIn("healthcheck timeout after 90s", redacted)
        self.assertNotIn("\r", redacted)

    def test_stage_error_prefix_cannot_bypass_continuation_redaction(self):
        cases = (
            "TOKEN=first-secret\npreflight failed continuation-secret\n",
            "TOKEN=first-secret\nhealthcheck timeout continuation-secret\n",
            "TOKEN=blank-secret\n\nblank-continuation-secret\n",
            "TOKEN=assign-secret\nordinary=continuation-secret\n",
            "TOKEN=first\n\npreflight failed leak-after-blank\n",
        )
        for sample in cases:
            with self.subTest(sample=sample):
                redacted = diag.redact_deploy_log(sample)
                for secret in (
                    "first-secret",
                    "continuation-secret",
                    "blank-secret",
                    "blank-continuation-secret",
                    "assign-secret",
                    "leak-after-blank",
                ):
                    self.assertNotIn(secret, redacted)

        strict_allowed = diag.redact_deploy_log(
            "Compose config failed\nTOKEN=first-secret\nstatus=1 stage=deploy_ai_runtime_ec2\n"
        )
        self.assertNotIn("first-secret", strict_allowed)
        self.assertIn("status=1 stage=deploy_ai_runtime_ec2", strict_allowed)
        self.assertIn("Compose config failed", strict_allowed)

    def test_redactor_runs_linearly_on_100kb_input(self):
        payload = ("http://" + ("a" * 50) + " line\n") * 1700
        start = time.monotonic()
        out = diag.redact_deploy_log(payload)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 2.0)
        self.assertLessEqual(len(out), 1200)

    def test_ssm_embedded_failure_blocks_redact_end_to_end_stderr(self):
        bash = shutil.which("bash")
        if not bash or os.name == "nt":
            self.skipTest("POSIX bash required for end-to-end SSM stderr test")
        escaped_tail = "LEAKED-E2E-TAIL"
        multiline_second = "e2e-second-secret"
        api_key_val = "e2e-api-key-1234"
        for script_name, rid in (
            ("deploy_staging_ai_runtime_ssm.py", "stg-12345-1"),
            ("deploy_production_ai_runtime_ssm.py", "prd-12345-1"),
        ):
            with self.subTest(script=script_name), tempfile.TemporaryDirectory() as tmp:
                env = {
                    "RUN_ID": "12345",
                    "RUN_ATTEMPT": "1",
                    "INFRA_SHA": "a" * 40,
                    "BUNDLE_SHA": "b" * 64,
                    "AWS_REGION": "ap-southeast-2",
                    "RELEASE_BUCKET": "release-bucket",
                    "RELEASE_ACCOUNT_ID": "123456789012",
                    "RELEASE_ID": rid,
                }
                with mock.patch.dict(os.environ, env, clear=False):
                    mod = runpy.run_path(str(ROOT / "scripts" / script_name), run_name="ssm_e2e_test")
                    full_script = mod["host_start_command"]()
                marker = 'DEPLOY_TARGET='
                block = full_script[full_script.index(marker):]
                work = Path(tmp)
                (work / "verified" / "scripts").mkdir(parents=True)
                fake_deploy = work / "verified" / "scripts" / "deploy_ai_runtime_ec2.sh"
                fake_deploy.write_text(
                    "#!/usr/bin/env bash\n"
                    "printf 'Compose config failed\\n'\n"
                    f"printf 'TOKEN=\"abc\\\\\"{escaped_tail}\"\\n'\n"
                    f"printf 'TOKEN=first\\n{multiline_second}\\n'\n"
                    "printf 'TOKEN=blank-secret\\n\\nblank-continuation-secret\\n'\n"
                    "printf 'TOKEN=assign-secret\\nordinary=continuation-secret-assign\\n'\n"
                    "printf 'TOKEN=first-blank\\n\\npreflight failed leak-after-blank\\n'\n"
                    "printf 'TOKEN=cont-preflight\\npreflight failed continuation-secret-pf\\n'\n"
                    "printf 'TOKEN=cont-health\\nhealthcheck timeout continuation-secret-hc\\n'\n"
                    f"printf 'X-Api-Key: {api_key_val}\\n'\n"
                    "printf 'postgres://user:p@ss@db.private/db\\n'\n"
                    "printf 'IMDS=169.254.169.254 IPv6=fd00::abcd\\n'\n"
                    "printf 'status=1 stage=deploy_ai_runtime_ec2\\n'\n"
                    "printf 'preflight failed\\n'\n"
                    "exit 17\n",
                    encoding="utf-8",
                )
                wrapped = f"WORK={work!s}\nARCHIVE=/dev/null\n{block}"
                result = subprocess.run(
                    [bash, "-c", wrapped],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 17)
                self.assertIn("status=17 stage=deploy_ai_runtime_ec2", result.stderr)
                self.assertIn("status=1 stage=deploy_ai_runtime_ec2", result.stderr)
                self.assertIn("Compose config failed", result.stderr)
                self.assertIn("preflight failed", result.stderr)
                for leaked in (
                    escaped_tail,
                    multiline_second,
                    "blank-continuation-secret",
                    "continuation-secret-assign",
                    "leak-after-blank",
                    "continuation-secret-pf",
                    "continuation-secret-hc",
                    api_key_val,
                    "ss@db.private",
                    "169.254.169.254",
                    "fd00::abcd",
                ):
                    self.assertNotIn(leaked, result.stderr)
                self.assertEqual(
                    (work / "failed").read_text(encoding="utf-8").splitlines()[0],
                    "status=17 stage=deploy_ai_runtime_ec2",
                )


if __name__ == "__main__":
    unittest.main()
