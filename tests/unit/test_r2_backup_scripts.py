import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class R2BackupScriptTests(unittest.TestCase):
    def setUp(self):
        self.backup = (ROOT / "scripts/backup_postgres_r2.sh").read_text(encoding="utf-8")
        self.restore = (ROOT / "scripts/restore_postgres_r2_disposable.sh").read_text(encoding="utf-8")

    def test_backup_requires_tls_dedicated_bucket_and_client_side_encryption(self):
        for setting in (
            "POSTGRES_CONTAINER",
            "POSTGRES_USER",
            "POSTGRES_DB",
            "R2_ENDPOINT",
            "R2_BACKUP_BUCKET",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AGE_RECIPIENT",
        ):
            with self.subTest(setting=setting):
                self.assertIn('"' + '$' + '{' + setting + ':?', self.backup)
        self.assertIn('[[ "$R2_ENDPOINT" == https://* ]]', self.backup)
        self.assertIn('age --recipient "$AGE_RECIPIENT"', self.backup)
        self.assertIn("pg_restore --list", self.backup)

    def test_backup_uploads_and_verifies_archive_before_publishing_manifest(self):
        archive_upload = self.backup.index('aws s3 cp "$ENCRYPTED_FILE"')
        remote_download = self.backup.index("get-object")
        remote_checksum = self.backup.index("REMOTE_SHA256")
        manifest_upload = self.backup.index('aws s3 cp "$MANIFEST_FILE"')
        self.assertLess(archive_upload, remote_download)
        self.assertLess(remote_download, remote_checksum)
        self.assertLess(remote_checksum, manifest_upload)
        self.assertIn('cmp --silent "$MANIFEST_FILE" "$REMOTE_MANIFEST"', self.backup)

    def test_backup_does_not_delete_remote_objects_or_prune_local_backup_sets(self):
        self.assertNotIn("delete-object", self.backup)
        self.assertNotIn("s3 rm", self.backup)
        self.assertIn("trap cleanup EXIT", self.backup)

    def test_restore_requires_explicit_disposable_target_and_checks_empty_database(self):
        self.assertIn("RESTORE_TARGET_CONFIRMATION:-}", self.restore)
        self.assertIn('== "DISPOSABLE_TARGET_ONLY"', self.restore)
        self.assertIn("^(restore|disposable)_", self.restore)
        self.assertIn("RESTORE_DOCKER_CONTEXT", self.restore)
        self.assertIn("USER_TABLE_COUNT", self.restore)
        self.assertIn('[[ "$USER_TABLE_COUNT" == "0" ]]', self.restore)

    def test_restore_verifies_both_hashes_before_any_database_write(self):
        source_check = self.restore.index('${RESTORE_POSTGRES_DB,,}" == "${SOURCE_DATABASE,,}')
        archive_download = self.restore.index('--key "$ARCHIVE_KEY" "$ENCRYPTED_FILE"')
        plain_check = self.restore.index("ACTUAL_PLAIN_SHA")
        empty_check = self.restore.index("USER_TABLE_COUNT")
        restore_call = self.restore.index('pg_restore -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB"')
        self.assertLess(source_check, archive_download)
        self.assertLess(archive_download, plain_check)
        self.assertLess(plain_check, empty_check)
        self.assertLess(empty_check, restore_call)
        self.assertIn("--single-transaction --exit-on-error --no-owner --no-privileges", self.restore)

    def test_restore_never_starts_or_stops_application_services(self):
        self.assertNotIn("docker compose", self.restore)
        self.assertNotIn("down -v", self.restore)
        self.assertNotIn("docker rm", self.restore)

    def test_scripts_never_pass_compose_only_dash_t_flag_to_docker_exec(self):
        # Standard `docker exec` rejects `-T` (exit 125); only `docker compose exec` accepts `-T`.
        pattern = re.compile(r"docker\b[^\n]*\bexec\s+(?:-[A-Za-z]*T\b|--no-tty\b)")
        for name, text in (
            ("backup_postgres_r2.sh", self.backup),
            ("restore_postgres_r2_disposable.sh", self.restore),
        ):
            with self.subTest(script=name):
                self.assertIsNone(pattern.search(text), f"{name} must not pass -T to docker exec")

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "POSIX bash shim test")
    def test_backup_and_restore_scripts_success_and_failure_paths_with_isolated_shims(self):
        # Binary payload containing NUL, high byte, LF, and CRLF verifies no TTY mangling.
        binary_dump = b"PGDMP\x00\x01\xff\x0a\x0dSYNTHETIC-ARCHIVE-PAYLOAD"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            store_dir = root / "r2"
            work_dir = root / "work"
            state_dir = root / "state"
            for d in (bin_dir, store_dir, work_dir, state_dir):
                d.mkdir(parents=True)
            age_key = root / "fake-age.key"
            age_key.write_text("FAKE-AGE-KEY-NOT-SECRET\n", encoding="utf-8")
            docker_log = state_dir / "docker.log"
            dump_src = state_dir / "dump.bin"
            dump_src.write_bytes(binary_dump)
            restored_out = state_dir / "restored.bin"

            _write_exec(
                bin_dir / "docker",
                """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "${SHIM_STATE}/docker.log"
# Strip optional --context <ctx> prefix.
if [[ "${1:-}" == "--context" ]]; then
  shift 2
fi
if [[ "${1:-}" == "context" && "${2:-}" == "show" ]]; then
  echo "disposable-ci"
  exit 0
fi
if [[ "${1:-}" != "exec" ]]; then
  echo "unexpected docker command: $*" >&2
  exit 99
fi
shift
# Strictly mimic standard docker exec rejecting -T.
if [[ "${1:-}" == "-T" ]]; then
  echo "unknown shorthand flag: 'T' in -T" >&2
  exit 125
fi
if [[ "${1:-}" == "-i" ]]; then
  shift
fi
container="$1"
shift
cmd="$1"
shift
if [[ "$cmd" == "pg_dump" ]]; then
  if [[ "${SHIM_DUMP_MODE:-ok}" == "empty" ]]; then
    exit 0
  elif [[ "${SHIM_DUMP_MODE:-ok}" == "fail" ]]; then
    echo "pg_dump failed" >&2
    exit 2
  fi
  cat "${SHIM_STATE}/dump.bin"
  exit 0
fi
if [[ "$cmd" == "pg_restore" && "${1:-}" == "--list" ]]; then
  data="$(cat | wc -c | tr -d ' ')"
  if [[ "${SHIM_LIST_FAIL:-0}" == "1" || "$data" == "0" ]]; then
    echo "pg_restore list failed" >&2
    exit 1
  fi
  echo "TOC ok ($data bytes)"
  exit 0
fi
if [[ "$cmd" == "pg_restore" ]]; then
  cat > "${SHIM_STATE}/restored.bin"
  if [[ "${SHIM_RESTORE_FAIL:-0}" == "1" ]]; then
    echo "pg_restore failed" >&2
    exit 3
  fi
  exit 0
fi
if [[ "$cmd" == "psql" ]]; then
  if [[ "${SHIM_TABLE_QUERY_COUNT:-0}" == "0" ]]; then
    count_file="${SHIM_STATE}/psql_calls"
    n=0
    [[ -f "$count_file" ]] && n="$(cat "$count_file")"
    n=$((n + 1))
    echo "$n" > "$count_file"
    if [[ "$n" == "1" ]]; then
      echo "${SHIM_INITIAL_TABLES:-0}"
    else
      echo "${SHIM_RESTORED_TABLES:-3}"
    fi
  fi
  exit 0
fi
echo "unexpected docker exec cmd: $cmd $*" >&2
exit 98
""",
            )

            _write_exec(
                bin_dir / "age",
                """#!/usr/bin/env bash
set -euo pipefail
mode="encrypt"
out=""
src=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --decrypt) mode="decrypt"; shift ;;
    --recipient|--identity) shift 2 ;;
    --output) out="$2"; shift 2 ;;
    *) src="$1"; shift ;;
  esac
done
python3 - "$mode" "$src" "$out" <<'PY'
import sys
mode, src, out = sys.argv[1:]
raw = open(src, "rb").read()
marker = b"FAKE-AGE-V1:"
if mode == "encrypt":
    open(out, "wb").write(marker + raw)
else:
    if not raw.startswith(marker):
        raise SystemExit("fake age decrypt failed")
    open(out, "wb").write(raw[len(marker):])
PY
""",
            )

            _write_exec(
                bin_dir / "aws",
                """#!/usr/bin/env bash
set -euo pipefail
python3 - "$@" <<'PY'
import os, shutil, sys
store = os.environ["SHIM_R2"]
args = sys.argv[1:]
def strip_s3(uri):
    assert uri.startswith("s3://"), uri
    return os.path.join(store, uri[5:].replace("/", os.sep))
if args[:2] == ["s3", "cp"]:
    src, dst = args[2], args[3]
    target = strip_s3(dst)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(src, target)
    raise SystemExit(0)
if args[:2] == ["s3api", "get-object"]:
    bucket = args[args.index("--bucket") + 1]
    key = args[args.index("--key") + 1]
    out = args[-1]
    src = os.path.join(store, bucket, key.replace("/", os.sep))
    if not os.path.exists(src):
        sys.stderr.write("NoSuchKey\\n")
        raise SystemExit(254)
    if os.environ.get("SHIM_CORRUPT_GET") == "1" and key.endswith(".dump.age"):
        with open(src, "rb") as fh:
            data = bytearray(fh.read())
        data[-1] ^= 0xFF
        open(out, "wb").write(data)
    else:
        shutil.copyfile(src, out)
    raise SystemExit(0)
sys.stderr.write(f"unexpected aws args: {args}\\n")
raise SystemExit(97)
PY
""",
            )

            base_env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "SHIM_STATE": str(state_dir),
                "SHIM_R2": str(store_dir),
                "POSTGRES_CONTAINER": "fake-pg-src",
                "POSTGRES_USER": "servicedesk",
                "POSTGRES_DB": "servicedesk",
                "R2_ENDPOINT": "https://r2.example.invalid",
                "R2_BACKUP_BUCKET": "fake-backup-bucket",
                "AWS_ACCESS_KEY_ID": "fake-key-id",
                "AWS_SECRET_ACCESS_KEY": "fake-secret-value",
                "AGE_RECIPIENT": "age1fake000000000000000000000000000000000000000000000000000000",
                "BACKUP_TMP_DIR": str(work_dir),
                "VERIFY_TMP_DIR": str(work_dir),
                "BACKUP_ID": "test-backup-001",
            }

            def run_script(script_name, extra_env=None):
                env = dict(base_env)
                if extra_env:
                    env.update(extra_env)
                return subprocess.run(
                    ["bash", str(ROOT / "scripts" / script_name)],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )

            # 1. Backup failure modes must never publish a manifest.
            manifest_path = store_dir / "fake-backup-bucket/postgres/servicedesk/test-backup-001.dump.age.manifest.json"
            for mode_name, extra in (
                ("empty_dump", {"SHIM_DUMP_MODE": "empty"}),
                ("failed_dump", {"SHIM_DUMP_MODE": "fail"}),
                ("failed_toc", {"SHIM_LIST_FAIL": "1"}),
                ("remote_sha_mismatch", {"SHIM_CORRUPT_GET": "1"}),
            ):
                with self.subTest(backup_failure=mode_name):
                    proc = run_script("backup_postgres_r2.sh", extra)
                    self.assertNotEqual(proc.returncode, 0, mode_name)
                    self.assertFalse(manifest_path.exists(), f"manifest published on {mode_name}")

            # 2. Backup success publishes manifest after round-trip SHA-256 check.
            ok_backup = run_script("backup_postgres_r2.sh")
            self.assertEqual(ok_backup.returncode, 0, ok_backup.stderr)
            self.assertTrue(manifest_path.exists())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["plaintext"]["sizeBytes"], len(binary_dump))

            restore_env = {
                "RESTORE_TARGET_CONFIRMATION": "DISPOSABLE_TARGET_ONLY",
                "RESTORE_DOCKER_CONTEXT": "disposable-ci",
                "RESTORE_POSTGRES_CONTAINER": "fake-pg-dst",
                "RESTORE_POSTGRES_USER": "servicedesk",
                "RESTORE_POSTGRES_DB": "restore_test_ci",
                "BACKUP_MANIFEST_KEY": "postgres/servicedesk/test-backup-001.dump.age.manifest.json",
                "AGE_IDENTITY_FILE": str(age_key),
            }

            # 3. Restore failure modes refuse overwrite / corrupt archive / failed restore.
            for mode_name, extra in (
                ("missing_confirmation", {"RESTORE_TARGET_CONFIRMATION": "NOPE"}),
                ("source_db_name_refused", {"RESTORE_POSTGRES_DB": "servicedesk"}),
                ("non_empty_target", {"SHIM_INITIAL_TABLES": "1"}),
                ("corrupt_remote_archive", {"SHIM_CORRUPT_GET": "1"}),
                ("restore_exit_nonzero", {"SHIM_RESTORE_FAIL": "1"}),
            ):
                with self.subTest(restore_failure=mode_name):
                    (state_dir / "psql_calls").unlink(missing_ok=True)
                    restored_out.unlink(missing_ok=True)
                    proc = run_script("restore_postgres_r2_disposable.sh", {**restore_env, **extra})
                    self.assertNotEqual(proc.returncode, 0, mode_name)
                    if mode_name != "restore_exit_nonzero":
                        self.assertFalse(restored_out.exists(), mode_name)

            # 4. Restore success preserves exact binary dump bytes and never invokes -T on docker exec.
            (state_dir / "psql_calls").unlink(missing_ok=True)
            restored_out.unlink(missing_ok=True)
            ok_restore = run_script("restore_postgres_r2_disposable.sh", restore_env)
            self.assertEqual(ok_restore.returncode, 0, ok_restore.stderr)
            self.assertEqual(restored_out.read_bytes(), binary_dump)
            self.assertNotIn("exec -T", docker_log.read_text(encoding="utf-8"))

            # 5. Source DB matching manifest database MUST be refused even with valid restore_ prefix.
            src_prefixed_env = {**base_env, "POSTGRES_DB": "restore_source", "BACKUP_ID": "test-src-prefixed"}
            ok_src_bk = subprocess.run(
                ["bash", str(ROOT / "scripts/backup_postgres_r2.sh")],
                env=src_prefixed_env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(ok_src_bk.returncode, 0, ok_src_bk.stderr)
            src_manifest_key = "postgres/restore_source/test-src-prefixed.dump.age.manifest.json"
            for bad_target in ("restore_source", "restore_Source"):
                with self.subTest(same_as_source=bad_target):
                    (state_dir / "psql_calls").unlink(missing_ok=True)
                    restored_out.unlink(missing_ok=True)
                    docker_log.write_text("", encoding="utf-8")
                    proc = run_script(
                        "restore_postgres_r2_disposable.sh",
                        {**restore_env, "BACKUP_MANIFEST_KEY": src_manifest_key, "RESTORE_POSTGRES_DB": bad_target},
                    )
                    self.assertNotEqual(proc.returncode, 0, bad_target)
                    self.assertIn("matches source database from manifest", proc.stderr, bad_target)
                    self.assertFalse(restored_out.exists(), bad_target)
                    self.assertEqual(docker_log.read_text(encoding="utf-8"), "", bad_target)

            # 6. Malformed or missing manifest database metadata MUST be refused before any DB call.
            valid_manifest = json.loads(
                (store_dir / "fake-backup-bucket" / src_manifest_key).read_text(encoding="utf-8")
            )
            for label, mut in (
                ("missing_database", lambda m: m.pop("database", None)),
                ("empty_database", lambda m: m.__setitem__("database", "")),
                ("nonstring_database", lambda m: m.__setitem__("database", 123)),
                ("ambiguous_database", lambda m: m.__setitem__("database", "restore_a;drop")),
                ("bool_size", lambda m: m["plaintext"].__setitem__("sizeBytes", True)),
            ):
                with self.subTest(bad_manifest=label):
                    bad_m = json.loads(json.dumps(valid_manifest))
                    mut(bad_m)
                    bad_key = f"postgres/restore_source/{label}.dump.age.manifest.json"
                    (store_dir / "fake-backup-bucket" / bad_key).write_text(json.dumps(bad_m), encoding="utf-8")
                    docker_log.write_text("", encoding="utf-8")
                    restored_out.unlink(missing_ok=True)
                    proc = run_script(
                        "restore_postgres_r2_disposable.sh",
                        {**restore_env, "BACKUP_MANIFEST_KEY": bad_key, "RESTORE_POSTGRES_DB": "restore_target_ci"},
                    )
                    self.assertNotEqual(proc.returncode, 0, label)
                    self.assertFalse(restored_out.exists(), label)
                    self.assertEqual(docker_log.read_text(encoding="utf-8"), "", label)

            # 7. Positive control: restore_source backup restores cleanly into a DIFFERENT empty DB.
            (state_dir / "psql_calls").unlink(missing_ok=True)
            restored_out.unlink(missing_ok=True)
            ok_diff_target = run_script(
                "restore_postgres_r2_disposable.sh",
                {**restore_env, "BACKUP_MANIFEST_KEY": src_manifest_key, "RESTORE_POSTGRES_DB": "restore_target_ci"},
            )
            self.assertEqual(ok_diff_target.returncode, 0, ok_diff_target.stderr)
            self.assertEqual(restored_out.read_bytes(), binary_dump)


if __name__ == "__main__":
    unittest.main()
