#!/usr/bin/env python3
"""Create a coordinated PostgreSQL + Cloudflare R2 recovery point in AWS S3.

The caller must freeze application writes before running this tool. AWS credentials
are resolved by boto3's default provider chain (prefer an EC2 instance profile).
R2 credentials are read only from the process environment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO


RECOVERY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,79}$")
ENVIRONMENTS = {"staging", "production", "disaster-recovery"}


def validate_recovery_id(value: str) -> str:
    if not RECOVERY_ID_RE.fullmatch(value):
        raise ValueError("recovery_id must be 3-80 safe characters (letters, digits, dot, underscore, hyphen)")
    return value


def sha256_stream(stream: BinaryIO, destination: BinaryIO, chunk_size: int = 1024 * 1024) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        digest.update(chunk)
        destination.write(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def verify_uploaded_object(s3_client: Any, bucket: str, key: str, expected_size: int, expected_sha256: str) -> None:
    head = s3_client.head_object(Bucket=bucket, Key=key)
    metadata = {str(k).lower(): str(v) for k, v in head.get("Metadata", {}).items()}
    if int(head.get("ContentLength", -1)) != expected_size:
        raise RuntimeError(f"S3 size verification failed for {key}")
    if metadata.get("sha256") != expected_sha256:
        raise RuntimeError(f"S3 SHA-256 metadata verification failed for {key}")

    response = s3_client.get_object(Bucket=bucket, Key=key)
    digest = hashlib.sha256()
    actual_size = 0
    body = response["Body"]
    try:
        for chunk in iter(lambda: body.read(1024 * 1024), b""):
            digest.update(chunk)
            actual_size += len(chunk)
    finally:
        body.close()
    if actual_size != expected_size or digest.hexdigest() != expected_sha256:
        raise RuntimeError(f"S3 read-back content verification failed for {key}")


def require_environment(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def dump_postgres(container: str, user: str, database: str, target: Path) -> None:
    command = [
        "docker", "exec", container, "pg_dump", "-U", user, "-d", database,
        "--format=custom", "--no-owner",
    ]
    with target.open("wb") as output:
        subprocess.run(command, check=True, stdout=output)
    if target.stat().st_size == 0:
        raise RuntimeError("PostgreSQL dump is empty")
    with target.open("rb") as archive:
        subprocess.run(["docker", "exec", "-i", container, "pg_restore", "--list"], check=True, stdin=archive, stdout=subprocess.DEVNULL)


def copy_r2_objects(source: Any, destination: Any, source_bucket: str, destination_bucket: str,
                    destination_prefix: str, work_dir: Path) -> list[dict[str, Any]]:
    paginator = source.get_paginator("list_objects_v2")
    records: list[dict[str, Any]] = []
    for page in paginator.paginate(Bucket=source_bucket):
        for item in page.get("Contents", []):
            source_key = str(item["Key"])
            if source_key.startswith("uploads/pending/"):
                continue
            object_key = f"{destination_prefix}/objects/{source_key}"
            with tempfile.TemporaryFile(dir=work_dir) as temporary:
                response = source.get_object(Bucket=source_bucket, Key=source_key)
                digest, size = sha256_stream(response["Body"], temporary)
                temporary.seek(0)
                destination.upload_fileobj(
                    temporary,
                    destination_bucket,
                    object_key,
                    ExtraArgs={"Metadata": {"sha256": digest, "source-etag": str(item.get("ETag", "")).strip('"')}},
                )
            verify_uploaded_object(destination, destination_bucket, object_key, size, digest)
            records.append({
                "source_key": source_key,
                "destination_key": object_key,
                "size_bytes": size,
                "sha256": digest,
                "source_etag": str(item.get("ETag", "")).strip('"'),
            })
    return records


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not args.confirm_writes_frozen:
        raise RuntimeError("Refusing backup: pass --confirm-writes-frozen only after API/Worker writes and object mutations are paused")
    if args.environment not in ENVIRONMENTS:
        raise ValueError(f"environment must be one of: {', '.join(sorted(ENVIRONMENTS))}")
    recovery_id = validate_recovery_id(args.recovery_id)

    container = require_environment("POSTGRES_CONTAINER")
    postgres_user = require_environment("POSTGRES_USER")
    postgres_db = require_environment("POSTGRES_DB")
    r2_endpoint = require_environment("R2_ENDPOINT")
    r2_access_key = require_environment("R2_ACCESS_KEY_ID")
    r2_secret_key = require_environment("R2_SECRET_ACCESS_KEY")
    r2_bucket = require_environment("R2_BUCKET")
    backup_bucket = require_environment("AWS_BACKUP_BUCKET")
    aws_region = os.environ.get("AWS_REGION", "ap-southeast-2")
    if backup_bucket == r2_bucket:
        raise RuntimeError("AWS backup bucket must be different from the source R2 bucket")

    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:
        raise RuntimeError("Install boto3 and botocore from requirements-backup.txt") from exc

    backup_role_arn = require_environment("AWS_BACKUP_ROLE_ARN")
    match = re.fullmatch(r"arn:aws:iam::(\d{12}):role/.+", backup_role_arn)
    if not match:
        raise ValueError("AWS_BACKUP_ROLE_ARN must be an IAM role ARN in the standard AWS partition")

    source_session = boto3.Session()
    source_account = source_session.client("sts").get_caller_identity()["Account"]
    target_account = match.group(1)
    if source_account == target_account:
        raise RuntimeError("AWS backup role must belong to a different AWS account than the source host")

    assumed = source_session.client("sts").assume_role(
        RoleArn=backup_role_arn,
        RoleSessionName="supportflow-offsite-backup",
        DurationSeconds=3600,
    )["Credentials"]
    backup_session = boto3.Session(
        aws_access_key_id=assumed["AccessKeyId"],
        aws_secret_access_key=assumed["SecretAccessKey"],
        aws_session_token=assumed["SessionToken"],
        region_name=aws_region,
    )
    aws = backup_session.client("s3", config=Config(signature_version="s3v4"))
    r2 = boto3.client(
        "s3",
        endpoint_url=r2_endpoint,
        aws_access_key_id=r2_access_key,
        aws_secret_access_key=r2_secret_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )

    prefix = f"supportflow/{args.environment}/{recovery_id}"
    existing = aws.list_objects_v2(Bucket=backup_bucket, Prefix=f"{prefix}/", MaxKeys=1)
    if existing.get("KeyCount", 0):
        raise RuntimeError(f"Recovery prefix already exists; refusing overwrite: s3://{backup_bucket}/{prefix}/")

    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    with tempfile.TemporaryDirectory(prefix="supportflow-backup-") as temporary_dir:
        work_dir = Path(temporary_dir)
        dump_path = work_dir / f"{postgres_db}.dump"
        dump_postgres(container, postgres_user, postgres_db, dump_path)
        dump_sha256, dump_size = sha256_file(dump_path)
        database_key = f"{prefix}/database/{postgres_db}.dump"
        with dump_path.open("rb") as dump:
            aws.upload_fileobj(
                dump, backup_bucket, database_key,
                ExtraArgs={"Metadata": {"sha256": dump_sha256, "database": postgres_db}},
            )
        verify_uploaded_object(aws, backup_bucket, database_key, dump_size, dump_sha256)

        object_records = copy_r2_objects(
            r2, aws, r2_bucket, backup_bucket, prefix, work_dir
        )
        manifest = {
            "schema_version": 1,
            "status": "COMPLETE",
            "recovery_id": recovery_id,
            "environment": args.environment,
            "created_at_utc": timestamp,
            "consistency": {
                "writes_frozen_by_operator": True,
                "operator_confirmation_required": True,
                "source_r2_bucket": r2_bucket,
                "excluded_r2_prefixes": ["uploads/pending/"],
                "source_database": postgres_db,
                "source_postgres_container": container,
            },
            "database": {
                "bucket": backup_bucket,
                "key": database_key,
                "size_bytes": dump_size,
                "sha256": dump_sha256,
                "format": "pg_dump-custom",
            },
            "objects": object_records,
            "object_count": len(object_records),
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
        manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
        manifest_key = f"{prefix}/manifest.json"
        aws.put_object(
            Bucket=backup_bucket,
            Key=manifest_key,
            Body=manifest_bytes,
            ContentType="application/json",
            Metadata={"sha256": manifest_sha256, "status": "complete"},
        )
        verify_uploaded_object(aws, backup_bucket, manifest_key, len(manifest_bytes), manifest_sha256)

    return {
        "status": "COMPLETE",
        "recovery_id": recovery_id,
        "manifest": f"s3://{backup_bucket}/{manifest_key}",
        "database_sha256": dump_sha256,
        "object_count": len(object_records),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", required=True, choices=sorted(ENVIRONMENTS))
    parser.add_argument("--recovery-id", required=True)
    parser.add_argument(
        "--confirm-writes-frozen",
        action="store_true",
        help="Operator attestation: API/Worker writes, upload confirmation, and object mutations are paused.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    try:
        print(json.dumps(run(parse_args()), ensure_ascii=False, sort_keys=True))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"backup failed: {error}", file=sys.stderr)
        sys.exit(1)
