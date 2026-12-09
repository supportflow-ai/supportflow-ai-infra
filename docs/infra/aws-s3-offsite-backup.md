# AWS S3 offsite backup — PostgreSQL + Cloudflare R2

Status: **implementation in review; not enabled on any environment**.

AWS S3 is a backup destination only. Cloudflare R2 remains the application's object storage under ADR-017. The backup bucket must be in a separate AWS account from the source host so a compromised source account cannot directly administer or delete the offsite copy.

## Safety and consistency gate

The backup utility deliberately requires the flag --confirm-writes-frozen. Before running it, an operator must:

1. Confirm the exact environment, Docker context, Compose project, PostgreSQL container, database, source R2 endpoint and bucket.
2. Pause API/Worker writes, upload confirmation, and all object mutation/deletion paths. Drain in-flight requests and jobs. Do not assume that merely pausing the Web UI is sufficient.
3. Keep writes paused until the tool exits with status=COMPLETE and the manifest is present in the destination bucket.
4. Resume services only after recording the recovery ID and manifest URI.

If the application cannot be placed into a verified write freeze, do not use this tool as a coordinated DB + object recovery point. A future online backup design needs a proven cross-store consistency mechanism (for example, immutable/versioned object semantics plus a DB/object inventory protocol). This implementation does not claim point-in-time consistency without the operator gate.

The utility copies all R2 objects except the uploads/pending/ prefix. It does not currently consume a Backend-generated list of confirmed attachment keys; therefore the manifest may include unreferenced/orphan objects. Reconcile the restored object inventory against Backend metadata before opening an isolated application.

## AWS destination account provisioning

Create the bucket and IAM role manually in the dedicated backup AWS account. Do not put account IDs, bucket names, role ARNs, or credentials in Git.

Recommended bucket controls:

- Block Public Access enabled; Object Ownership set to bucket-owner-enforced; no public ACLs or policies.
- Versioning enabled.
- Default encryption enabled (prefer SSE-KMS with a dedicated key and restricted key policy).
- Bucket policy denies requests without TLS and grants access only to the dedicated backup role.
- Apply the 30-day retention policy in `docs/infra/aws-s3-lifecycle-30-days.json` after provisioning and validating the destination bucket. Current backup objects expire after 30 days; noncurrent versions are purged 1 day after becoming noncurrent, and expired delete markers are cleaned up. The backup utility itself never deletes backups.
- Consider S3 Object Lock only if the bucket is created with the required Object Lock capability and the retention/legal-hold policy has been explicitly approved.

The source host's instance role needs only sts:AssumeRole on the destination backup role. The destination role trust policy must name the exact source instance role ARN. The destination role's permissions should be restricted to the backup bucket and supportflow/* prefix:

- s3:ListBucket on the bucket, constrained by s3:prefix to supportflow/*.
- s3:PutObject and s3:GetObject on arn:aws:s3:::BUCKET/supportflow/*.
- If SSE-KMS is used, grant only the required KMS data-key/encrypt/decrypt permissions on the dedicated key.

The backup utility checks that the assumed destination role belongs to a different AWS account from the source host. It does not create buckets, roles, policies, KMS keys, lifecycle rules, or Object Lock configuration. Apply the lifecycle JSON only after confirming the bucket name/prefix and the retention policy in the AWS account; this PR does not apply it to a live bucket.

## Runtime dependencies and environment

Install the isolated backup dependency set:

    python3 -m pip install -r requirements-backup.txt

Set these variables in a protected environment file or secret manager. Do not put credentials in command arguments, shell history, Git, or logs.

| Variable | Purpose |
|---|---|
| POSTGRES_CONTAINER | Exact running PostgreSQL container name/ID for the selected environment |
| POSTGRES_USER | Database role permitted to run pg_dump |
| POSTGRES_DB | Database to back up |
| R2_ENDPOINT | HTTPS S3-compatible endpoint for the source Cloudflare account |
| R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY | R2 token with read/list access to the source bucket only |
| R2_BUCKET | Exact source R2 bucket |
| AWS_BACKUP_ROLE_ARN | Cross-account IAM role ARN in the dedicated backup account |
| AWS_BACKUP_BUCKET | Private destination S3 bucket |
| AWS_REGION | Region of the destination bucket; defaults to ap-southeast-2 |

The source host must obtain its source AWS credentials from an approved provider such as its EC2 instance profile. No long-lived AWS access key is required. The source role assumes AWS_BACKUP_ROLE_ARN for the S3 operations.

## Create a recovery point

Run from a trusted host with Docker access to the selected PostgreSQL container and network access to R2 and AWS STS/S3. Generate a unique recovery ID and retain it in the change/operations record.

    python3 scripts/backup_recovery_point.py \
      --environment production \
      --recovery-id prod-YYYYMMDDTHHMMSSZ \
      --confirm-writes-frozen

Use staging for staging and disaster-recovery only for a designated DR source. Do not reuse a recovery ID. The script refuses an existing destination prefix.

The utility:

1. Runs pg_dump in custom format and validates the archive with pg_restore --list.
2. Uploads the database dump to the unique recovery prefix.
3. Lists and copies each non-pending R2 object, calculating SHA-256 while streaming it through a temporary local file.
4. Reads each uploaded S3 object back and verifies byte count and SHA-256 against the source content.
5. Writes manifest.json last, with status COMPLETE, recovery ID, UTC timestamp, source identifiers, object inventory, byte counts and SHA-256 hashes. It reads the manifest back and verifies it too.

A recovery point is valid only when the command exits successfully and manifest.json reports status: COMPLETE. A prefix without a complete manifest is an incomplete attempt; do not restore from it. The temporary working directory is removed at exit. Ensure free disk space is sufficient for the largest individual R2 object plus the database dump.

Destination layout:

    s3://AWS_BACKUP_BUCKET/
      supportflow/ENVIRONMENT/RECOVERY_ID/
        database/DATABASE.dump
        objects/...
        manifest.json

The application must remain write-frozen until the manifest is complete. Record the recovery ID, manifest URI, command result, operator, source SHA/release ID, PostgreSQL version and migration level in the protected operations record. Never paste the manifest if it contains sensitive object keys into a public issue.

## Isolated restore exercise

Restore only into a newly provisioned isolated PostgreSQL instance and a dedicated non-production R2 bucket. Keep API, Worker, scheduled jobs and public ingress stopped during restore. Never point restore commands at the production container or production R2 bucket.

1. Assume the read-only restore role in the backup account and download manifest.json. Check status, environment, recovery ID and manifest SHA metadata with head-object.
2. Download the database archive and verify its SHA-256 and byte count against manifest.json; run pg_restore --list.
3. Download objects/ to a protected temporary directory. For every object, verify its local SHA-256 and size against the corresponding manifest record before uploading it to the isolated R2 bucket using the original source key.
4. Restore the database into an empty isolated database with pg_restore --single-transaction --no-owner --no-privileges. Recreate roles/grants according to the isolated environment's policy; the archive does not replace cluster-level role management.
5. Reconcile every attachment metadata record against the restored object key, size and checksum. Record missing, extra and mismatched objects. Do not start the application while any required object is missing or mismatched.
6. Start only the isolated stack and run authorized download, denied-access, and upload → confirm → download tests. Record elapsed restore time (RTO), recovery point age (RPO), operator and evidence.

This PR adds the backup utility and automated unit/CI checks; it does not provision AWS resources, execute a production backup, or claim a successful restore. The first isolated restore must be observed and recorded before treating the backup path as operational.
