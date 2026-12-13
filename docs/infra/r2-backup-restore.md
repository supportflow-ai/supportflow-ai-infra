# PostgreSQL offsite backup to Cloudflare R2

Status: **implementation in progress; not a production backup control yet**.

## Scope and safety boundaries

- The backup bucket must be separate from `supportflow-prod`, `supportflow-staging`, and every attachment bucket. Do not use an application bucket as the backup destination.
- The backup script uses PostgreSQL custom format, validates the archive with `pg_restore --list`, encrypts it with age, uploads it, downloads it again, and verifies the encrypted SHA-256 before publishing the manifest.
- The manifest is uploaded last and is the commit marker. A backup without its manifest is incomplete and must not be restored.
- The restore script requires an explicit disposable-target confirmation, a Docker context, and a database name beginning with `restore_` or `disposable_`. It refuses a target containing user tables and restores in one transaction. It does not create/drop databases or start/stop application services.
- Neither script changes EC2, DNS, production Compose services, database volumes, or application buckets. Do not schedule either script on production until the operational prerequisites and recovery test have been approved.

## R2 bucket and credentials

Provision the backup bucket outside Compose. Use a dedicated private bucket, for example `supportflow-backup-prod`, with no public development URL and no custom domain.

Use separate credentials:
- Backup job: Object Read & Write on the backup bucket only. Read access is needed to download and verify the object it just uploaded.
- Restore operator: Object Read only on the backup bucket.
- Neither token should have access to the application attachment bucket unless a separately reviewed object-backup workflow requires it.

Configure an R2 lifecycle policy on the backup bucket only after the retention period has been approved. The scripts intentionally do not delete remote objects. Do not apply attachment lifecycle rules such as `uploads/pending/` to the backup bucket.

Required tools on the operator/backup host: Docker CLI, AWS CLI v2, age, Python 3, and core utilities (`sha256sum`, `awk`, `wc`, `cmp`). R2 endpoint and credentials are supplied through environment variables and must never be committed or printed.

## Create a backup

Generate an age key pair in an approved secrets-management environment. Store only the public recipient in the protected runtime configuration as `AGE_RECIPIENT`. Keep the private identity outside Git and provide it only to an authorized restore operator.

Set these environment variables in a protected shell or secret manager:
- `POSTGRES_CONTAINER`: exact PostgreSQL container in the verified Docker context.
- `POSTGRES_USER` and `POSTGRES_DB`: database dump identity.
- `R2_ENDPOINT`: HTTPS S3 endpoint for the Cloudflare account.
- `R2_BACKUP_BUCKET`: dedicated backup bucket.
- `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`: backup-bucket-only token.
- `AGE_RECIPIENT`: age public recipient.
- Optional: `R2_BACKUP_PREFIX` (default `postgres`), `BACKUP_TMP_DIR` (default `/var/tmp`), and `BACKUP_ID` (generated when omitted).

Run from a shell where the Docker context has already been verified:

```bash
bash scripts/backup_postgres_r2.sh
```

A successful run prints the archive key, manifest key, and both checksums. The script removes its local temporary workspace after completion. Record the backup ID, UTC time, source environment, PostgreSQL version, migration marker, archive checksum, manifest key, and operator in the protected operations record. Do not put database contents, secrets, or private age identities in GitHub artifacts or PR comments.

## Restore into a disposable database

Prepare a separate disposable PostgreSQL instance with its own Docker context, container, volume, and empty database. Do not attach the production or staging volume. Do not run API, Worker, Migrator, or other writers against the target during restore.

Provide:
- `RESTORE_TARGET_CONFIRMATION=DISPOSABLE_TARGET_ONLY`
- `RESTORE_DOCKER_CONTEXT`: the exact Docker context for the disposable instance.
- `RESTORE_POSTGRES_CONTAINER`, `RESTORE_POSTGRES_USER`, and `RESTORE_POSTGRES_DB`; the database name must start with `restore_` or `disposable_`.
- `R2_ENDPOINT`, `R2_BACKUP_BUCKET`, and `BACKUP_MANIFEST_KEY`.
- `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`: read-only backup-bucket token.
- `AGE_IDENTITY_FILE`: path to the protected private age identity file.

Run:

```bash
bash scripts/restore_postgres_r2_disposable.sh
```

The script downloads the manifest and encrypted archive, verifies encrypted and plaintext SHA-256 and sizes, validates the custom archive, confirms that the target has no user tables, and restores with `--single-transaction`. It does not restore cluster-level roles or grants; recreate target-specific roles/grants from the approved runbook before starting any application process. Compare migration history and representative business invariants and record RPO/RTO.

The disposable-name and confirmation checks are guardrails, not a substitute for verifying the Docker context and volume. The operator must independently confirm the target is isolated before execution.

## Important limitation: attachment objects are not included yet

A PostgreSQL dump alone is **not a complete SupportFlow recovery point** while attachment metadata references objects in R2. The existing operations runbook requires one Recovery Point ID that binds:
1. the PostgreSQL dump;
2. an inventory of every confirmed object referenced by the database at that point;
3. copies of those objects in a separate backup bucket/prefix;
4. checksums and sizes that can be reconciled during restore.

Backend owns the attachment metadata and must provide a stable, point-in-time inventory/export contract. Until that contract and the corresponding object-copy/verification workflow exist, this implementation is only a database offsite backup and database restore test. Do not claim full application backup readiness or use it as the sole disaster-recovery control.

## Validation

CI validates shell syntax and static safety contracts. CI does not access production databases, backup buckets, age private identities, or EC2. A real restore test must use a disposable PostgreSQL instance and a non-production backup bucket before this process can be considered operationally verified.