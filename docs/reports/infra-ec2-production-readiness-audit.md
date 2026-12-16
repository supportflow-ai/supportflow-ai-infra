# SupportFlow AI — Infrastructure EC2 Production Readiness Audit

| Item | Value |
|---|---|
| Audit date | 2026-11-19 |
| Repository | `supportflow-ai/supportflow-ai-infra` (local checkout `supportflow-ai-infra/`) |
| Branch | `dev` (up to date with `origin/dev` as of last local fetch; no fetch performed during audit) |
| Commit | `7999f7c10a54be14279fc4b44880ac5607576872` |
| Audit type | Read-only, static. No deployment, no EC2 access, no image publish, no source modification. |
| Target | AWS EC2 Ubuntu x86_64, ap-southeast-2, domain `[REDACTED_DOMAIN]`, images from GHCR |

Secrets policy for this report: no secret value is reproduced. Where secret-like values exist in Git, only file and line are given.

---

## Section 1 — Executive Summary

### Overall readiness: **NOT READY (NO-GO)**

The infrastructure repository contains good building blocks (digest-only release manifest tool, digest-validated release Compose, application-scoped MinIO credentials, a hardened gateway config in `nginx/conf.d/default.conf`, passing unit tests), but it cannot be deployed to EC2 production under the mandatory decisions in the brief.

### Critical blockers (P0)

| ID | Blocker |
|---|---|
| INF-01 | There is no single authoritative production Compose file. Three full-stack files (`compose.yaml`, `deploy/compose.release.yml`, `deploy/compose.system.yml`) disagree on PostgreSQL image, NGINX config, service names, JWT values, DB credentials and network. |
| INF-02 | Every production-capable Compose file deploys MinIO, `minio-init`, a MinIO volume and a storage listener on the gateway. This breaks mandatory decisions 7–9. |
| INF-03 | There is no Cloudflare R2 configuration path. The backend upload flow uses **S3 presigned POST policies** (`PresignedPostPolicyAsync`), which Cloudflare R2 does not support according to its published S3-compatibility documentation. R2 uploads will fail until the backend changes. (Not tested against live R2.) |
| INF-04 | PostgreSQL is inconsistent: `compose.yaml` uses `pgvector/pgvector:pg17` and the other files use `postgres:16-alpine`. Volume names also differ between files. Depending on which file is used, EC2 would either refuse to start (PG17 against a PG16 data directory) or start on a **new empty volume**. Data preservation is not guaranteed. |
| INF-05 | There is no HTTPS. The gateway only listens on `:80`. No `443`, no certificates, no redirect, no HSTS. Passwords and JWTs would travel in cleartext to the production domain. |
| INF-06 | Infra CI never runs on `dev`, because `ci.yml` only triggers on `main`/`master`. No `publish.yml` or `deploy-production.yml` exists, and nothing deploys immutable digests to EC2. |

### Deployment recommendation

**Do not deploy the current `dev` branch to EC2.** First fix the P0 items, in this order: define one production Compose file (PG16-compatible, no MinIO, R2 env contract, HTTPS); change backend upload signing to R2-compatible presigned PUT; enable infra CI on `dev`; add publish and deploy workflows that use digests. Then rehearse a backup and restore of the existing PG16 data before the first production deployment.

### Finding counts

| Severity | Count |
|---|---|
| P0 | 6 |
| P1 | 12 |
| P2 | 10 |
| **Total** | **28** |

---

## Section 2 — Repository Baseline

### Git state (read-only commands executed)

| Check | Result |
|---|---|
| `git branch --show-current` | `dev` ✅ |
| `git rev-parse HEAD` | `7999f7c10a54be14279fc4b44880ac5607576872` |
| `git status` | Clean tracked tree; `Your branch is up to date with 'origin/dev'` |
| `git diff` | Empty (no uncommitted changes to tracked files) |
| Untracked files | `docs/reports/` holds 3 pre-existing untracked reports: `cicd-final-diff-review-sprint2.md`, `cicd-standardization-sprint2.md`, `project-wide-ci-implementation.md` (plus this audit report) |
| Remotes | `origin` → `github.com/supportflow-ai/supportflow-ai-infra.git`; `fork` → personal fork `vonguyenkiet/supportflow-ai-infra.git` |

Recent history (`git log -10 --oneline`):

```
7999f7c fix(minio): install mc to /usr/bin, configure non-root tmpfs permissions, and curl healthcheck
701325c fix(infra): configure root user and curl healthcheck for ephemeral minio integration test
d41caed fix(infra): add deploy/nginx config and update minio-init to build from upstream Dockerfile
64c31ee chore(infra): harmonize runtime compose, source lock, smoke test and upstream minio build
ca618c5 Merge pull request #6 from supportflow-ai/docs/tai-lieu-chung-supportflow
0b33965 docs(du-an): cập nhật mốc đối chiếu tài liệu chung
5ba6bec docs(du-an): tổng hợp tài liệu chung SupportFlow AI
77ba2db feat(infra): bổ sung bản phát hành theo digest và bảo vệ vùng tải tệp
807a4af fix(infra): chuẩn hóa cấu hình và sửa khởi tạo MinIO
3b84106 chore: initialize infrastructure repository
```

### Repository structure (tracked files)

```
.env.example, .env.local.example, example.env        # env templates (root)
.gitattributes, .gitignore, README.md
.github/workflows/ci.yml                             # only workflow
compose.yaml                                         # JSON Compose: full stack by image (pg17/pgvector, MinIO)
compose.local.yaml                                   # JSON override: builds from sibling repos
docker-compose.yml                                   # local deps: postgres16, MinIO, minio-init, mailpit
deploy/.env.example, deploy/example.env              # identical deploy templates
deploy/compose.release.yml                           # digest-only release stack (pg16, MinIO)
deploy/compose.system.yml                            # full stack built from sibling repos (pg16, MinIO)
deploy/minio/Dockerfile                              # builds MinIO + mc from source
deploy/nginx/nginx.conf                              # gateway config used by compose.yaml (CI smoke)
deploy/smoke/smoke-test.{sh,ps1}                     # API smoke (requires seeded demo users)
deploy/README.md
docs/infra/*.md, docs/project/*.md, docs/release-and-storage.md
nginx/nginx.conf, nginx/conf.d/default.conf          # gateway config used by release/system
scripts/assemble_release.py                          # builds release.json + images.env from digest evidence
scripts/init_minio_buckets.sh, scripts/wait_for_services.sh, scripts/run_smoke_tests.py
sources.lock.json                                    # pinned source SHAs + digests
storage/pending-upload-lifecycle.json
tests/unit/*, tests/integration/*, tests/smoke/*
```

### Sibling repositories inspected (read-only, via `git show origin/dev:<path>`, no checkout)

| Repo | Local checkout branch | `origin/dev` head (last fetch) | Notes |
|---|---|---|---|
| `ai-it-service-desk` (backend) | `chore/sync-main-into-dev` (not dev) | `ef043b3` (2026-11-07) | Audited at `origin/dev`. **.NET 10** (SDK 10.0.300, aspnet 10.0.8), not .NET 8. |
| `ai-it-service-desk-web` | detached at `3c7d31b` | `20d49f8` (2026-11-05) | Audited at `origin/dev`. |
| `ai-service` | `devops/sync-ai-service` with 5 modified files | `00b6a8a` (2026-11-06) | Audited at `origin/dev`. Local uncommitted changes were not touched. |

Cross-repo facts depend on the last local fetch. Anything newer on GitHub is **NOT VERIFIED**.

---

## Section 3 — Architecture Assessment

### 3.1 Compose file roles (as found)

| File | Intended role | Actually used by | PostgreSQL | Storage | NGINX config | App images |
|---|---|---|---|---|---|---|
| `docker-compose.yml` | Local dependencies only | Developers; infra CI `config` | `postgres:16-alpine` | MinIO (built) + init + Mailpit | none | none |
| `compose.yaml` (+ `compose.local.yaml`) | "Runtime" stack / CI smoke | Infra CI `smoke` job | **`pgvector/pgvector:pg17`** | MinIO, **no init**, root creds to API | `deploy/nginx/nginx.conf` | `${*_IMAGE}` (local build via override) |
| `deploy/compose.system.yml` | Full stack built on host | README quickstart, infra CI `config` | `postgres:16-alpine` | MinIO (built) + init | `nginx/conf.d/default.conf` | **built from `../../<repo>`** |
| `deploy/compose.release.yml` | Staging/production by digest | `docs/release-and-storage.md`, unit tests | `postgres:16-alpine` | MinIO from GHCR + init | `nginx/conf.d/default.conf` | `${*_IMAGE}` digests, `pull_policy: always` |

**What EC2 production actually used historically:** NOT VERIFIED. The historical inventory (API×2, gateway, *frontend*, worker, PG16, MinIO) uses the name `frontend`, which matches `compose.yaml` naming (`compose.release.yml`/`compose.system.yml` call it `web`), but `compose.yaml` uses PG17, which contradicts the observed PG16. The EC2 stack was most likely started from an older revision or ad-hoc files under `/opt/supportflow/deploy`.

**Closest to the target architecture:** `deploy/compose.release.yml`. It uses only images (no builds), requires digests, keeps PG16, has two identical API services, makes migration a hard dependency, and uses the hardened NGINX config. It should become the single production file after INF-02/03/04/05 are fixed.

### 3.2 Local architecture
`docker-compose.yml` provides PG16, MinIO + idempotent init, and Mailpit, all bound to `[REDACTED_IP]`. The apps run on the host. This is suitable for development. MinIO is correctly local-only here.

### 3.3 CI architecture
- Infra `ci.yml` has three jobs: `validate-configs`, `minio-integration`, `smoke`. It runs only on `main`/`master`.
- The smoke job builds backend and web from pinned SHAs using `compose.yaml` + `compose.local.yaml`, with `APP_ENVIRONMENT=Development`, **no ai-service**, root MinIO credentials and the **non-production** NGINX config (`deploy/nginx/nginx.conf`). It does not exercise the release stack.
- App repos (backend/web/AI) each have quality gates plus a `publish` job (manual `workflow_dispatch` + `publish_images=true`, only on `main`/`dev`, `packages: write`). Each push is tagged `sha-<commit>` and the job uploads digest evidence JSON. This part matches the target model.

### 3.4 Production architecture (target vs current)

```
Target:   Internet ─443/80─> gateway(nginx, TLS) ─> web | api-1,api-2 ─> postgres(PG16, existing volume)
                                                       └─> worker ─┘        └─> ai-service (internal only)
          api/worker ─HTTPS─> Cloudflare R2 (private bucket, presigned PUT/GET issued by backend)

Current release file adds: minio, minio-init, minio volume, gateway :9000 storage listener; no TLS;
          AI adapter disabled (Ai__Enabled unset); single DB superuser for runtime.
```

### 3.5 Storage separation

| Requirement | Current state | Status |
|---|---|---|
| MinIO only local | MinIO in `compose.yaml`, `compose.release.yml`, `compose.system.yml` | FAIL |
| R2 in production | No R2 variables, endpoint, region or bucket anywhere in infra | FAIL |
| No public bucket | MinIO bucket created private (no anonymous policy) ✅; R2 N/A | PARTIAL |
| Backend owns authorization | Backend issues presigned URLs after authorization (`GenerateAttachmentUploadUrlUseCase`) ✅ | PASS (design) |
| AI Service has no storage credentials | `ai-service` env in release/system has only token/env/provider ✅; AI code has no S3 dependency ✅ | PASS |

---

## Section 4 — File-by-file Findings

Format: **ID — Severity — Title**, followed by file, current behavior, problem, evidence, proposed change, impact and required test.

### P0 findings

#### INF-01 — P0 — No single authoritative production Compose definition
- **Files:** `compose.yaml`, `deploy/compose.release.yml`, `deploy/compose.system.yml`
- **Current behavior:** Three full-stack definitions coexist, each with different topology.
- **Technical problem:** They conflict on the PG image (`compose.yaml:4` pg17 vs `compose.release.yml:13` / `compose.system.yml:16` pg16), service names (`frontend` at `compose.yaml:92` vs `web` at `compose.release.yml:186`), NGINX config (`compose.yaml:173` → `deploy/nginx/nginx.conf` vs `compose.release.yml:204-205` → `nginx/…`), JWT issuer/audience (`compose.yaml:104-105` vs `compose.release.yml:93-94`), DB credentials (separate runtime/migration strings at `compose.yaml:62,102` vs a single superuser at `compose.release.yml:78,91`), migration service name (`migrate`/`seed-roles` vs `migration`), and network (fixed subnet at `compose.yaml:197-201` vs default at `compose.release.yml:213-215`). CI smoke tests `compose.yaml`, while the docs point production at `compose.release.yml`. What is tested is not what would be deployed.
- **Proposed change:** Designate `deploy/compose.release.yml` (renamed, e.g., `deploy/compose.production.yml`) as the only EC2 file. Mark `compose.yaml` + `compose.local.yaml` as CI/local-only, or delete them after porting their good parts (runtime/migration credential split, `KnownNetworks`, fixed subnet). Retire `compose.system.yml` from production docs, or make it a local override.
- **Impact:** Removes ambiguity about what runs on EC2 and makes CI test the real artifact.
- **Required test:** `docker compose -f deploy/compose.production.yml config --quiet` in CI with synthetic digests; full-stack smoke against this same file.

#### INF-02 — P0 — Production stacks deploy MinIO
- **Files:** `deploy/compose.release.yml:28-68,202,219-220`; `deploy/compose.system.yml:31-72,207,226-227`; `compose.yaml:26-55,117-119`; `nginx/conf.d/default.conf:82-96`
- **Current behavior:** The release stack runs `minio`, `minio-init` (with a root credential and app user creation), the `minio-data` volume, and gateway port `9000` proxying to MinIO. API/Worker read `Minio__Endpoint: minio:9000`.
- **Technical problem:** This violates mandatory decisions 7–9. The default MinIO image `ghcr.io/supportflow-ai/servicedesk-minio:RELEASE.2025-10-15T17-29-55Z` (`compose.release.yml:32,49`) is published by no workflow in any repo, so its existence in GHCR is NOT VERIFIED and the pull would probably fail. API `depends_on: minio-init: service_completed_successfully` (`:115-116,150-151,172-173`) couples production startup to MinIO.
- **Proposed change:** Remove `minio`, `minio-init`, the `minio-data` volume, the gateway `9000` port and the NGINX `listen 9000` server block from the production file. Remove `minio-init` from the `depends_on` of api-1/api-2/worker. Keep MinIO only in `docker-compose.yml` (local) and `tests/integration/compose.minio.yml`. Optionally move the storage server block into a local-only NGINX include.
- **Impact:** Satisfies the storage decision, shrinks the attack surface, and removes a dependency on an unpublished image.
- **Required test:** A unit test asserting that the production config has no service whose image or build contains `minio`, no volume named `*minio*`, and no published port other than 80/443. Run `nginx -t` on the production NGINX config.

#### INF-03 — P0 — No Cloudflare R2 support; backend upload signing is R2-incompatible
- **Files (infra):** `deploy/compose.release.yml:96-101,131-136,161-166`; `deploy/example.env:28-36`
- **Files (backend, `origin/dev`):** `src/backend/ServiceDesk.Infrastructure/Storage/MinioObjectStorageService.cs:106-117` (L115 `PresignedPostPolicyAsync`), `:35-37`; `src/backend/ServiceDesk.Infrastructure/DependencyInjection.cs:61-72`; `src/backend/Modules/Ticketing/.../GenerateAttachmentUploadUrlUseCase.cs:62`; `src/backend/ServiceDesk.Infrastructure/Options/MinioOptions.cs:6-28`
- **Current behavior:** Storage configuration is MinIO-shaped (`Minio__Endpoint`, `Minio__PublicEndpoint`, `Minio__AccessKey/SecretKey`, `Minio__Bucket`; `Minio__UseSsl` is never set in release). Uploads are issued as **presigned POST policies** (form upload with content-range constraints). Downloads use presigned GET. The internal client (`DependencyInjection.cs:67-68`) sets no region; the signing client uses `Region` (default `us-east-1`).
- **Technical problem:**
  1. Cloudflare R2's S3-compatibility documentation lists presigned URLs for GET/HEAD/PUT/DELETE, but **POST object (browser form upload / POST policy) is not supported**. The current upload flow would fail on R2. Live R2 behavior was not tested in this audit (no credentials), so this must be confirmed with a disposable test bucket.
  2. Infra has no R2 variables. The R2 endpoint has the form `https://<account_id>.r2.cloudflarestorage.com` and needs `UseSsl=true`, which the release file never sets. R2's region is `auto`; `us-east-1` is documented as an alias. Behavior with the MinIO .NET SDK is NOT VERIFIED.
  3. The MinIO SDK uses path-style addressing for non-AWS hosts. R2 supports path-style, but this is NOT VERIFIED with this SDK version.
  4. `CopyAsync` uses `x-amz-copy-source-if-match` (`MinioObjectStorageService.cs:121`). Conditional copy support on R2 is NOT VERIFIED.
  5. The pending-upload lifecycle (`storage/pending-upload-lifecycle.json`) is applied only via `mc ilm import` against MinIO. For R2 it must be set via the Cloudflare dashboard/API or S3 `PutBucketLifecycleConfiguration`.
  6. A browser → R2 direct PUT requires a **CORS rule on the R2 bucket** allowing the production origin. Nothing configures this.
- **Proposed change:**
  - **Backend (Developer):** Add a provider-neutral `Storage` options section, or extend `MinioOptions` with `Region`, `UseSsl` and `ForcePathStyle`. Replace `CreateUploadAsync` POST policy with **presigned PUT**: sign `Content-Type` and, where possible, `Content-Length`, enforce size and type again at commit time via `StatAsync` (already present), and keep the short expiry. Apply the region to both clients. Add an integration test that runs against MinIO with the same PUT contract.
  - **Infra:** Define production variables (`STORAGE_ENDPOINT=<account>.r2.cloudflarestorage.com`, `STORAGE_USE_SSL=true`, `STORAGE_REGION=auto`, `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`, `STORAGE_PUBLIC_ENDPOINT=https://<account>.r2.cloudflarestorage.com`). Pass them **only** to api-1, api-2 and worker. Use an R2 API token scoped to **Object Read & Write on the single bucket**.
  - **Cloudflare (Org/Account owner):** Create a private bucket (no public r2.dev URL, no custom public domain), set CORS for `https://[REDACTED_DOMAIN]` (methods PUT and GET, headers `content-type`), and set a lifecycle rule expiring `uploads/pending/` after 1 day.
- **Impact:** Without this, attachment upload is broken in production.
- **Required test:** A disposable R2 bucket test that, using the backend storage adapter, creates a presigned PUT, uploads, stats, copies with ETag, issues a presigned GET and deletes. Plus a negative test that an unauthorized user cannot obtain a URL (existing backend tests).

#### INF-04 — P0 — PostgreSQL version and volume inconsistency endangers existing data
- **Files:** `compose.yaml:4,11,192`; `deploy/compose.release.yml:13,19,217-218`; `deploy/compose.system.yml:16,23,224-225`; `docker-compose.yml:16,25,90-91`
- **Current behavior:**
  - `compose.yaml` uses `pgvector/pgvector:pg17` (Debian/glibc) with an unnamed volume `postgres_data`, which becomes `<project>_postgres_data`.
  - Release uses `postgres:16-alpine` (musl) with volume `supportflow-${DEPLOY_ENV}-postgres-data`.
  - System uses `supportflow-system-postgres-data`. Local uses `supportflow-postgres-data`.
- **Technical problem:**
  1. PG17 cannot open a PG16 data directory: the container exits with "database files are incompatible with server". Mounting the existing PG16 volume into `compose.yaml` is unsafe and forbidden by decision 13.
  2. The release file with `DEPLOY_ENV=production` creates a **new, empty** volume `supportflow-production-postgres-data`. The existing EC2 volume name is NOT VERIFIED, but it was almost certainly not created under this name. The deployment would "succeed" against an empty DB (migrations + seed-roles), which looks like data loss to users, while the old volume stays orphaned.
  3. Switching between `postgres:16-alpine` (musl) and a Debian-based PG16 image (e.g., `pgvector/pgvector:pg16`) on the same data directory is the same major version but uses **different collation libraries**. Text indexes can silently become corrupt. This needs `REINDEX`, or better, dump/restore.
  4. **pgvector is not required at runtime today.** Backend `origin/dev` has no `vector` column, no `HasPostgresExtension("vector")`, and only a `NoOpEmbeddingService`. The AI service has no database dependency. The PG17/pgvector image is therefore not needed for the first production deployment.
- **Proposed change:**
  - First deployment: keep **PG16 with the same image family as the existing EC2 container** (inspect it read-only on EC2: `docker inspect` image, `PG_VERSION`). Pin the exact minor version and, ideally, the digest. Reference the **existing volume by name** with `external: true` (Section 6.2).
  - PG17 + pgvector later: dump/restore into a new volume (Section 6.2). Never mount the PG16 directory into PG17.
- **Impact:** Protects existing production data (decisions 12–14).
- **Required test:** A pre-deploy script on EC2 that refuses to proceed if the target volume is missing, empty, or has a `PG_VERSION` different from the image major version. A restore rehearsal of the latest dump into a disposable container.

#### INF-05 — P0 — No HTTPS / TLS termination
- **Files:** `nginx/conf.d/default.conf:12-14`; `deploy/compose.release.yml:200-202`; `docs/infra/operations-runbook.md:45-54`
- **Current behavior:** The gateway listens on `80` only, with `server_name localhost`. The runbook describes certbot manually and "open 443 in compose.system.yml", but nothing implements it.
- **Technical problem:** Login credentials, JWTs (1440-minute lifetime) and presigned URLs would go over plain HTTP. `X-Forwarded-Proto $scheme` would always be `http`. Browsers will block mixed content when presigned R2 HTTPS URLs are used from an HTTP page (only partially, but the posture is unacceptable either way).
- **Proposed change:** Add `listen 443 ssl; http2 on;` with `server_name [REDACTED_DOMAIN]`, a `301` redirect from `:80` (keep `/.well-known/acme-challenge/` on 80), HSTS, and mounted cert paths (read-only) from `/etc/letsencrypt` or a certbot sidecar volume. Publish `443:443`. Alternative: Cloudflare proxy in front, with Full (strict) and an origin certificate. Either way the origin must speak TLS.
- **Impact:** Mandatory for a public production domain.
- **Required test:** Run `nginx -t` with test certificates in CI. Post-deploy smoke: `curl -I http://… → 301`, `curl https://…/health/live → 200`, HSTS header present.

#### INF-06 — P0 — Infra CI does not run on `dev`; no publish/deploy pipeline
- **Files:** `.github/workflows/ci.yml:6-10`; no `publish.yml` / `deploy-production.yml` anywhere
- **Current behavior:** `push`/`pull_request` only on `[main, master]`. The deployment branch `dev` gets no infra validation. There is no workflow that turns app digests into an EC2 deployment.
- **Technical problem:** Every change merged to `dev` is unvalidated. Deployment would be manual and unrepeatable, with no approval gate.
- **Proposed change:** Add `dev` to triggers (`push: [dev, main]`, `pull_request: [dev, main]`). Create `publish.yml` (or keep publishing in the app repos, which already exist) and `deploy-production.yml` (Section 5).
- **Impact:** Enables the required CI → GHCR → approval → EC2 flow.
- **Required test:** Open a PR to `dev` and confirm that all infra jobs run and are required by branch protection.

### P1 findings

#### INF-07 — P1 — Two divergent NGINX configs; the one CI tests is the insecure one
- **Files:** `deploy/nginx/nginx.conf:1-47` (used by `compose.yaml:173`); `nginx/conf.d/default.conf:1-96` (used by release/system)
- **Comparison:**

| Aspect | `nginx/conf.d/default.conf` | `deploy/nginx/nginx.conf` |
|---|---|---|
| `/internal` block | `location ^~ /internal { return 403; }` (L29-32) | **missing** |
| Security headers | nosniff, SAMEORIGIN, Referrer-Policy (+ obsolete X-XSS) (L17-20) | **none** |
| Swagger | not routed | **`/swagger` proxied** (L43-46). The app disables Swagger outside Development (`Program.cs:134-139`), but CI runs Development. |
| `/api` | `= /api` 308 + `/api/` → cluster with forwarded headers incl. Prefix (L35-57) | `/api/` only, forces `Connection "upgrade"` on every request (L33) |
| `/health` | proxied with forwarded headers (L60-68) | proxied, Host only (L37-40) |
| Load balancing | upstream with `max_fails`, `keepalive 32` (L1-5) | plain upstream, no keepalive (L1-4) |
| Body size | 50M | 50M |
| Timeouts | connect 5s, read/send 60s (L24-26) | defaults |
| Frontend upstream | `web:80` (L8) | `frontend:80` (L15) |
| Error handling | none custom | none custom |
| `server_tokens off` | yes (in `nginx/nginx.conf:28`) | no (default nginx.conf) |

- **Technical problem:** CI smoke validates a gateway that differs from production, and the CI gateway lacks the `/internal` protection that `tests/smoke/gateway_routing_test.py:41-49` expects. There is no internal route in the backend today (`origin/dev` has no `/internal` mapping), and the AI service is not routed by NGINX or published, so there is no live exposure. The control is still untested where it matters.
- **Proposed change:** Make `nginx/nginx.conf` + `nginx/conf.d/default.conf` (plus TLS from INF-05) the single authoritative config. Delete `deploy/nginx/nginx.conf`, or turn it into a symlink/copy that a test checks for byte-equality. Point `compose.yaml` (if kept) at the same files. Remove `/swagger` routing. Add `location ~ ^/api/internal { return 403; }` defensively.
- **Impact:** Removes config drift and ensures tested == deployed.
- **Required test:** Run `tests/smoke/gateway_routing_test.py` in the CI smoke job against the authoritative config. Add assertions that `/swagger` returns 404 and that `/internal/*` and `/api/internal/*` return 403.

#### INF-08 — P1 — Forwarded headers not trusted in release → shared auth rate-limit bucket
- **Files:** `deploy/compose.release.yml:84-118` (no `ReverseProxy__*`), `:213-215` (no fixed subnet); backend `Program.cs:117-124`; `Modules/Identity/.../AuthRateLimiting.cs:46`
- **Current behavior:** The backend trusts `X-Forwarded-For/Proto` only from configured `ReverseProxy:KnownProxies/KnownNetworks`. The release file sets neither, and its network has a random subnet. `compose.yaml:111` does set `[REDACTED_IP]/24` with a fixed subnet.
- **Technical problem:** In production, `RemoteIpAddress` is the gateway container IP. The auth rate limiter partitions by `RemoteIpAddress`, so **all users share one login rate-limit window**. One attacker or a busy office can lock everyone out of login (429), and audit logs record the gateway IP. `Request.Scheme` remains `http` behind TLS.
- **Proposed change:** Give the production network a fixed subnet (e.g., `[REDACTED_IP]/24`) and set `ReverseProxy__KnownNetworks__0` for api-1/api-2. In NGINX, set `X-Forwarded-For $remote_addr` (overwrite, not append) on the edge, or set `real_ip` handling if Cloudflare proxy is used.
- **Impact:** Restores correct per-client rate limiting and client IP logging.
- **Required test:** Smoke: run 2 logins from distinct `X-Forwarded-For` values through the gateway and confirm independent rate limits (or log inspection). Unit test asserting `ReverseProxy__KnownNetworks__0` equals the network subnet.

#### INF-09 — P1 — AI integration silently disabled in production; AI image target ambiguous
- **Files:** `deploy/compose.release.yml:102-103,137-138,167-168,176-185`; backend `AiOptions.cs:7`, `AIAssistanceModule.cs:31-32`; AI `Dockerfile:30-43`; AI `.github/workflows/ci.yml` publish step (no `target:`)
- **Current behavior:** Release passes `Ai__Endpoint` and `Ai__BearerToken` but **not `Ai__Enabled`**. The backend registers `NoOpTicketClassificationService` unless `Ai:Enabled=true`. The AI container runs but is never called. The AI publish job builds without `target`, so it builds the **last stage `embeddings`** (CPU torch + downloaded model, 120s start period), not `runtime`.
- **Technical problem:** Production would ship without AI classification and without anyone noticing (fallback is "Unavailable"). The published AI image is likely far larger than needed for `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=rule`. Image size and memory on EC2 are NOT VERIFIED. The AI service has no healthcheck dependency, but that is fine because the backend has a NoOp/circuit fallback.
- **Proposed change:** Add `Ai__Enabled: "true"` (and optionally `Ai__TimeoutSeconds`) for api-1, api-2 and worker. Decide on the AI image target explicitly (`target: runtime` unless embeddings are needed) in the AI publish workflow. Add a `depends_on: ai-service: condition: service_started` (not healthy, so AI outage does not block API).
- **Impact:** Delivers the AI feature. Smaller image, faster deploy.
- **Required test:** Smoke step: create a ticket, then assert the classification result is not `Unavailable` (or call AI `/health/ready` from inside the network). Unit test asserting `Ai__Enabled == "true"` in the production config.

#### INF-10 — P1 — Runtime services use the PostgreSQL superuser
- **Files:** `deploy/compose.release.yml:15-17,78,91,126,160`
- **Current behavior:** API, Worker and migration all connect as `POSTGRES_USER` (the cluster owner/superuser created by the image). `compose.yaml` already separates `RUNTIME_DATABASE_CONNECTION_STRING` and `MIGRATION_DATABASE_CONNECTION_STRING`.
- **Technical problem:** An SQL injection or app compromise has full cluster privileges (DROP DATABASE, `COPY … PROGRAM`). The backend has a `check-production` command (`ServiceDesk.Database/Program.cs:8,36`) that is never used.
- **Proposed change:** Create a migration/owner role and a least-privilege runtime role (DML only). Pass separate connection strings. Run `check-production` before app start. This needs a one-time SQL step on the existing DB, done by the DBA/Developer with a backup taken first.
- **Impact:** Limits blast radius.
- **Required test:** Integration test: the runtime role cannot `CREATE TABLE`/`DROP`; the migration role can apply migrations.

#### INF-11 — P1 — Migration safety: no pre-migration backup, re-runs on every `up`
- **Files:** `deploy/compose.release.yml:69-83,112-116`
- **Current behavior:** `migration` runs `migrate && seed-roles`. A non-zero exit blocks api/worker (`service_completed_successfully`) ✅. It runs on every `docker compose up` (`pull_policy: always`). No backup or restore step precedes it.
- **Technical problem:** EF Core migrations are forward-only in practice. A bad migration on production data has no automated recovery point. A failed migration leaves the **old containers stopped or replaced** depending on how `up` is invoked, so the outage persists until manual action.
- **Proposed change:** In the deploy workflow: (1) `pg_dump -Fc` to `/opt/supportflow/backups/<release>-<timestamp>.dump` and verify with `pg_restore --list`; (2) `docker compose run --rm migration`; (3) only on success, `docker compose up -d --no-deps api-1 api-2 worker web gateway`. Keep the previous release's `images.env` for rollback.
- **Impact:** Makes migration failure recoverable.
- **Required test:** A CI job that applies migrations from the previously deployed DB image's schema to the new one on a disposable PG16 (upgrade path test), not just on an empty database.

#### INF-12 — P1 — Missing healthchecks, resource limits and hardening on several services
- **Files:** `deploy/compose.release.yml:154-212`
- **Current behavior:**
  - `gateway`, `web`, `worker` and `ai-service` have no Compose healthcheck. The API and AI images do have Dockerfile `HEALTHCHECK`s (backend `Api/Dockerfile:26`, AI `Dockerfile:26-27`).
  - `web.depends_on` uses the short form (`:190-192`).
  - No service has `mem_limit`, `cpus` or `deploy.resources` (confirmed via `config --format json`: all `no-limits`).
  - No `read_only`, `cap_drop` or `security_opt: no-new-privileges`.
- **Technical problem:** On a small EC2 instance, the .NET services, PG and AI (with torch) can OOM the host with no isolation. `--wait` deploys cannot detect a dead gateway or worker.
- **Proposed change:**
  - Add healthchecks: gateway `wget -qO- http://[REDACTED_IP]/health/live`; web `wget -q --spider http://[REDACTED_IP]/`; worker heartbeat file or process check; ai-service rely on the image healthcheck.
  - Add memory limits sized to the instance type (NOT VERIFIED), `security_opt: [no-new-privileges:true]`, `cap_drop: [ALL]` where possible, and `restart: unless-stopped` (already present).
- **Impact:** Safer `--wait` deployments and host stability.
- **Required test:** `docker compose config` unit test asserting every long-running service has a healthcheck and memory limit.

#### INF-13 — P1 — CI smoke test does not represent production
- **Files:** `.github/workflows/ci.yml:63-115`; `compose.yaml`; `.env.local.example:2`
- **Current behavior:** The smoke job builds backend and web from `sources.lock.json` SHAs. It runs `APP_ENVIRONMENT=Development`, no `ai-service`, no `minio-init` (bucket `servicedesk` never created; the API uses root MinIO credentials at `compose.yaml:107-108`), and no `Minio__PublicEndpoint`. It uses `deploy/nginx/nginx.conf`. Step 8 only checks that an upload URL is *returned*, not that an upload works. `aiService` in `sources.lock.json` is never used.
- **Technical problem:** A green smoke test says little about the production stack.
- **Proposed change:** Run smoke against the production Compose file (INF-01) with digests from the release manifest (pulled from GHCR) or locally built images tagged identically. Include ai-service, `APP_ENVIRONMENT=Production` (with test secrets), the real gateway config and `gateway_routing_test.py`, plus an actual upload through a presigned URL (MinIO stands in for R2 locally, using the same PUT contract).
- **Impact:** Catches the real defects before EC2.
- **Required test:** The smoke job itself.

#### INF-14 — P1 — Cross-repo private checkout uses the default `GITHUB_TOKEN`
- **Files:** `.github/workflows/ci.yml:85-94`
- **Current behavior:** `actions/checkout` of `supportflow-ai/ai-it-service-desk` and `…-web` with no `token:`.
- **Technical problem:** The default `GITHUB_TOKEN` is scoped to the running repository. With private sibling repos this checkout fails (or only works if repos are public). No run logs were available, so the outcome is NOT VERIFIED.
- **Proposed change:** Use a GitHub App installation token (`actions/create-github-app-token`) with `contents: read` on the three app repos (Org Owner creates the App). Better: pull the published GHCR images instead of rebuilding sources in infra CI, which needs `packages: read` granted to the infra repo on each package.
- **Impact:** Makes the smoke job runnable with private repos.
- **Required test:** Workflow run on a PR to `dev`.

#### INF-15 — P1 — Secret-like values and default credentials committed to Git
- **Files and lines (values not reproduced):**
  - `deploy/.env.example` L12 (`POSTGRES_PASSWORD`), L16 (`MINIO_ROOT_PASSWORD`), L26 (`AI_S2S_BEARER_TOKEN`), L35 (`MINIO_APP_ACCESS_KEY`). These **do not look like placeholders** (long, random-looking strings).
  - `deploy/example.env` has the same lines (identical file).
  - `docs/infra/operations-runbook.md:33` contains the MinIO root user/password for local defaults inline.
  - `docker-compose.yml:21,42-43` have weak local defaults.
  - Demo user password hard-coded in `.env.local.example:12`, `deploy/smoke/smoke-test.sh:6,53` and `deploy/smoke/smoke-test.ps1:9`.
- **Technical problem:** If anyone copied `deploy/example.env` to EC2 (the README instructs `cp example.env .env`), the production secrets are public to everyone with repo access and in Git history forever. Whether these values were used on EC2 is NOT VERIFIED. If seed-demo ever ran in production, demo accounts with a known password exist.
- **Proposed change:** Replace the values with obvious placeholders (`<generate: openssl rand -base64 48>`). Treat all four as compromised and **rotate them if they were ever used** on EC2. Verify that no demo users exist in production (backend `seed-demo` refuses Production? NOT VERIFIED). Remove credentials from the runbook. Add a secret scanner (gitleaks) to CI. Do **not** rewrite Git history without Org Owner approval.
- **Impact:** Prevents credential reuse from Git.
- **Required test:** gitleaks in CI. A startup validator already rejects some placeholder JWT/AI tokens (backend `JwtOptionsValidator.cs:20-22`, AI `config.py` unsafe-token list).

#### INF-16 — P1 — Release pinning not wired; lock file stale; GHCR contents unverified
- **Files:** `sources.lock.json:1-12`; `scripts/assemble_release.py`; `deploy/compose.release.yml`
- **Current behavior:** `sources.lock.json` pins backend `51b16fb` (17 commits behind `origin/dev`), web `3c7d31b` (15 behind) and AI `7c09102` (8 behind), plus five digests. Nothing consumes `digests`. `assemble_release.py` produces `images.env`, but no `releases/` directory or workflow uses it.
- **Technical problem:** It is unclear which images are "the release". Whether those digests exist in GHCR (packages are private) is NOT VERIFIED; the `gh` CLI was not authenticated during the audit.
- **Proposed change:** Single source of truth: commit `releases/<release-id>/release.json` + `images.env` to infra via PR (reviewable, auditable). The deploy workflow reads that file. Drop `digests` from `sources.lock.json` or validate consistency with a test.
- **Impact:** Traceable and immutable deployments.
- **Required test:** A unit test that every `images.env` in `releases/` passes `assemble_release` validation. A CI step that verifies each digest exists via `docker buildx imagetools inspect` (needs `packages: read`).

#### INF-17 — P1 — Backup strategy insufficient for production
- **Files:** `docs/infra/operations-runbook.md:7-24`
- **Current behavior:** Manual `pg_dump` against container `supportflow-postgres` (the local container name). The release stack's container name differs (`supportflow-production-postgres-1`). Restore uses `--clean`. No schedule, no off-host copy, no retention, no restore rehearsal. Object storage backup is not addressed.
- **Proposed change:**
  - Nightly `pg_dump -Fc` via systemd timer or cron on EC2 to `/opt/supportflow/backups` with retention, plus an off-host copy (S3 in ap-southeast-2 with SSE, or a separate R2 bucket using a write-only token). Add an EBS snapshot policy (AWS Admin).
  - Run a documented, rehearsed restore into a scratch container.
  - Take a mandatory pre-deploy dump (INF-11).
  - For R2: enable bucket versioning/retention if available, or accept the risk explicitly.
- **Impact:** Recoverability.
- **Required test:** A monthly restore drill with row-count/checksum comparison.

#### INF-18 — P1 — Rollback is not implemented
- **Files:** none (missing)
- **Current behavior:** No deploy script, no record of the previously deployed release on EC2, no rollback procedure.
- **Proposed change:** See Section 8. Persist `/opt/supportflow/deploy/releases/current` → `<release-id>/images.env` and keep `previous`. Rollback runs `docker compose --env-file .env --env-file releases/previous/images.env up -d --no-deps api-1 api-2 worker web ai-service gateway` **without running migration**. It is only allowed when the schema is backward compatible (expand/contract).
- **Required test:** A rollback rehearsal on staging (deploy N, deploy N+1, roll back to N, then smoke).

### P2 findings

#### INF-19 — P2 — Release file not self-contained; build contexts don't match EC2 directory names
- **Files:** `deploy/compose.release.yml:64-65,204-205`; `deploy/compose.system.yml:79,96,129,162,184,194`; `compose.local.yaml:5,14,23,29,39,45`
- **Problem:** The release stack bind-mounts `../nginx/*`, `../scripts/*` and `../storage/*`, so EC2 needs an infra checkout at the exact matching commit next to the env files. `compose.system.yml` builds from `../../ai-it-service-desk`, `../../ai-service` and `../../ai-it-service-desk-web`, but EC2 directories are `/opt/supportflow/src/{backend,frontend,ai-service,infra}`. From `/opt/supportflow/src/infra/deploy` those paths resolve to non-existent `/opt/supportflow/src/ai-it-service-desk` etc. With the GHCR model, EC2 should not build at all.
- **Change:** Deploy infra at a pinned commit (git archive or checkout of a tag) to `/opt/supportflow/deploy/<release-id>/`, or bake the gateway config into a versioned `supportflow-gateway` image published to GHCR (preferred: immutable). Do not rename EC2 directories. Mark `compose.system.yml` as local-only.
- **Test:** The deploy script verifies the infra commit matches `release.json`.

#### INF-20 — P2 — Backend targets .NET 10, project docs state .NET 8
- **Files (backend):** `global.json:3`, `src/backend/*/Dockerfile:1,19`
- **Problem:** Documentation mismatch. The runtime image is `aspnet:10.0.8` with `$APP_UID` (non-root ✅). No action is needed for EC2 because images are prebuilt, but the docs and ADRs should be corrected.
- **Test:** None (documentation).

#### INF-21 — P2 — JWT configuration inconsistent across files
- **Files:** backend `appsettings.json:5-10` and `JwtOptions.cs:14-20` (`ServiceDesk` / `ServiceDeskClient` / 60 min); `compose.yaml:104-105` (same, hard-coded); `deploy/compose.release.yml:93-95,128-130` and `compose.system.yml:103-105` (`supportflow-auth` / `supportflow-api` / 1440 min)
- **Problem:** Within a single stack, api-1 and api-2 receive identical values, so validation works. Across files the issuer and audience differ, and a switch invalidates all existing tokens (users must log in again). The 24-hour token lifetime is long for an internal IT tool. Clock skew is not configured (library default 5 min). The worker does not need JWT (correct).
- **Change:** Choose one canonical pair and set it explicitly in the production file. Recommended: keep the backend defaults (`ServiceDesk` / `ServiceDeskClient`) unless the historical EC2 deployment used `supportflow-auth` (NOT VERIFIED; check EC2 `.env` read-only). Reduce expiry to 60–120 min, or add refresh tokens.
- **Test:** A unit test asserting api-1 and api-2 have identical `Jwt__*` keys.

#### INF-22 — P2 — Detailed health report publicly reachable
- **Files:** `nginx/conf.d/default.conf:59-68`; backend `Program.cs:162-181`
- **Problem:** `/health` returns check names, descriptions and durations to the Internet. `location /health` is also a prefix match (`/healthanything`).
- **Change:** Expose only `= /health/live` and `= /health/ready` publicly. Restrict `/health` to `allow [REDACTED_IP]; deny all;` or internal callers.
- **Test:** The gateway routing test asserts `/health` returns 403 externally.

#### INF-23 — P2 — Security headers incomplete
- **Files:** `nginx/conf.d/default.conf:17-20`
- **Problem:** No `Strict-Transport-Security`, `Content-Security-Policy` or `Permissions-Policy`. `X-XSS-Protection` is obsolete. Headers set at server level are dropped in any location that adds its own `add_header`; none does today, but this is fragile.
- **Change:** Add HSTS (after TLS), a CSP compatible with the Vite build and the R2 origin (`connect-src 'self' https://<account>.r2.cloudflarestorage.com`), and Permissions-Policy. Remove X-XSS-Protection.
- **Test:** Header assertions in the gateway smoke test.

#### INF-24 — P2 — Unpinned or floating base images
- **Files:** `compose.yaml:168` (`nginx:alpine`); `deploy/compose.release.yml:13,199` (`postgres:16-alpine`, `nginx:1.27-alpine`, no digest); `deploy/minio/Dockerfile:3,10` (`golang:1.26-bookworm`; `mc` cloned from **unpinned HEAD**); web `Dockerfile:10` (`nginx:alpine`)
- **Change:** Pin by digest in the production file (PG, NGINX). Pin the web runtime to a version. Pin `mc` to a release tag (local only).
- **Test:** A unit test rejecting `image:` references without `@sha256:` in the production file.

#### INF-25 — P2 — Network exposure posture (host level unverified)
- **Files:** `deploy/compose.release.yml:200-202`
- **Current:** The gateway binds `[REDACTED_IP]:80` (correct for public); storage `[REDACTED_IP]:9000` (removed by INF-02); PG, AI, API and worker are not published ✅. No Docker socket mounts anywhere ✅. The EC2 Security Group and UFW state are NOT VERIFIED (historically the instance may have had SSH open to the world).
- **Change:** SG inbound should be 80 and 443 from `[REDACTED_IP]/0` (or Cloudflare IP ranges only if proxied), and 22 restricted to admin IPs, or closed entirely using SSM Session Manager.
- **Test:** AWS Admin reviews the SG; run `nmap` from outside after deploy (out of scope here).

#### INF-26 — P2 — Duplicate templates and outdated documentation
- **Files:** `.env.example` = `example.env`; `deploy/.env.example` = `deploy/example.env` (same content per inspection); `README.md:22-55` (structure omits `compose.yaml`, `compose.release.yml`, `tests/unit`); `README.md:116-118` (mc version text contradicts the Dockerfile, which builds HEAD); `deploy/README.md:3,79` (describes `compose.system.yml` build-on-host as Staging/Production)
- **Change:** Keep one template per environment (`deploy/production.env.example` with placeholders only). Update docs to the single production flow.
- **Test:** A docs link/consistency check (optional).

#### INF-27 — P2 — Published images are rebuilt, not the exact tested images
- **Files (app repos):** backend `.github/workflows/ci.yml:53-58` (build `:ci` images) vs `:60-119` (publish rebuilds); web and AI follow the same pattern
- **Problem:** The publish job rebuilds from the same SHA in a separate job. This is reproducible in practice (locked restores), but it is not byte-identical to what was tested. Mitigated by the same SHA and locked dependencies. Provenance and SBOM are enabled ✅.
- **Change:** Build once with buildx, push to GHCR as `sha-<commit>` only after tests pass in the same job, or test the pushed digest.
- **Test:** Compare the digest recorded in evidence to the digest used by smoke.

#### INF-28 — P2 — NGINX containers run master as root
- **Files:** `deploy/compose.release.yml:199` (`nginx:1.27-alpine`); web `Dockerfile:10`
- **Problem:** The standard images run the master process as root (workers as `nginx`). API, Worker, Database tool (`$APP_UID`), AI (`app`) and MinIO (uid 10001) are non-root ✅. PG drops to `postgres` ✅.
- **Change:** Use `nginxinc/nginx-unprivileged` (port 8080 inside) for web. Keep the gateway as root only if binding 80/443 inside the container, or map `80:8080`.
- **Test:** `docker inspect --format '{{.Config.User}}'` check in CI.

---

## Section 5 — GitHub Actions and GHCR

### 5.1 Existing workflow status

| Repo / workflow | Triggers | Tests | Publishes | Permissions | Status |
|---|---|---|---|---|---|
| infra `ci.yml` | push/PR to `main`, `master` only | compose config (2 files), unit tests, `nginx -t`, py_compile, MinIO integration, full smoke | no | `contents: read` ✅ | **FAIL for dev** (INF-06), smoke not representative (INF-13), cross-repo checkout (INF-14) |
| backend `ci.yml` | push `main, dev, staging, codex/**`; all PRs; dispatch | docs, unit, integration (PG), AI contract, docker build ×3 | `publish` job: dispatch + `publish_images` + `main`/`dev` + org owner check; `needs: backend` | top-level `contents: read`; job `packages: write` ✅ | PASS (design) |
| web `ci.yml` | push `main, dev, codex/**, feature/**`; dispatch | (not fully reviewed) | same pattern ✅ | `packages: write` in publish job | PASS (design, partially reviewed) |
| AI `ci.yml` | all pushes/PRs; dispatch | quality + container HTTP check | same pattern; **no `target`** (INF-09) | `packages: write` in publish job | PASS with caveat |

A failed test cannot publish: `publish` jobs have `needs:` on the test job in all three app repos ✅. Infra CI masks no secrets because it uses only template values; logs print no secrets except the template values that are already committed (INF-15).

### 5.2 Required workflow design

**`ci.yml` (infra; app repos already have equivalents)**
- Triggers: `pull_request: [dev, main]`, `push: [dev, main]`.
- Jobs: `compose-validate` (production file with synthetic digests, local file); `nginx-validate` (authoritative config + test certs); `unit` (`tests/unit`); `secret-scan` (gitleaks); `integration-minio` (local storage contract); `smoke` (production Compose with release-manifest digests pulled from GHCR, Production env with throwaway secrets, MinIO standing in for R2 through a local override, gateway routing tests, upload via presigned PUT).
- Permissions: `contents: read`, `packages: read`.

**`publish.yml` (per app repo; formalize the existing `publish` jobs)**
- Trigger: `workflow_run` of CI on `dev` with `conclusion == success`, or keep `workflow_dispatch` gated by `needs`.
- Build once, push `ghcr.io/supportflow-ai/<image>:sha-<40-char sha>`, record the digest, upload evidence. Optionally send a `repository_dispatch` to infra with the evidence, which opens a PR adding `releases/<id>/`.
- Permissions: `contents: read`, `packages: write`, `id-token: write` (only if signing with cosign/attestations), `attestations: write` (optional).

**`deploy-production.yml` (infra)**
- Trigger: `workflow_dispatch` with input `release_id`. Runs only from `dev`.
- `environment: production`, with required reviewers and a deployment-branch rule of `dev` only (Org Owner/repo admin configures this).
- Steps:
  1. Check out infra at the commit containing `releases/<id>`.
  2. Validate the manifest (`assemble_release` validation).
  3. Verify that the digests exist (`docker buildx imagetools inspect`).
  4. Connect to EC2 via **AWS SSM Run Command using GitHub OIDC** (preferred) or SSH with pinned `known_hosts`.
  5. On EC2: `docker login ghcr.io` with the job's short-lived token (`packages: read`), then `docker compose pull`, then `docker logout ghcr.io`.
  6. Run the pre-flight: PG volume exists and is non-empty, `PG_VERSION` matches.
  7. Take a pre-migration `pg_dump -Fc` and verify it.
  8. `docker compose run --rm migration`.
  9. `docker compose up -d --wait --no-deps api-1 api-2 worker ai-service web gateway`.
  10. Health: `https://[REDACTED_DOMAIN]/health/ready`.
  11. Smoke: a read-only smoke that never seeds demo data in production.
  12. On failure, roll back app images to `releases/previous` (no DB rollback) and alert.
  13. On success, update the `current`/`previous` pointers.
- Permissions: `contents: read`, `packages: read`, `id-token: write` (AWS OIDC).
- Concurrency: `group: deploy-production`, `cancel-in-progress: false`.

### 5.3 Permissions

| Actor | Permission | Notes |
|---|---|---|
| App repo publish jobs | `contents: read`, `packages: write` | Already in place ✅ |
| Infra CI / deploy | `contents: read`, `packages: read` | Infra repo must be granted **Read** on each of the 5 packages under *Package settings → Manage Actions access* (Org Owner / package admin) |
| EC2 pull | **read-only** | Preferred: the deploy job's ephemeral `GITHUB_TOKEN` (`packages: read`), passed to EC2 for a single `docker login`, then logout. No long-lived credential on disk. Fallback: a classic PAT with **only** `read:packages` from a dedicated machine user (GHCR does not accept fine-grained PATs for container pulls as of the audit), stored root-only (`/root/.docker/config.json`, 0600), rotated regularly. Never `write:packages`. |
| Cross-repo source checkout (if kept) | GitHub App token, `contents: read` on the 3 app repos | Org Owner creates and installs the App |

**Package visibility:** Packages published from private repos are private by default and inherit access from the linked repository. Keep them **private** (decision 1). Organization policy must allow Actions to access packages, and package creation may be restricted by org settings (Org Owner, NOT VERIFIED).

### 5.4 Secrets (GitHub Environment `production`)

| Secret | Purpose |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` (or `EC2_SSH_PRIVATE_KEY` + `EC2_KNOWN_HOSTS`) | Deploy channel (OIDC role preferred) |
| `GHCR_PULL_TOKEN` (only if not using the job token) | Read-only pull |
| `SMOKE_USER_EMAIL`, `SMOKE_USER_PASSWORD` | Dedicated low-privilege production smoke account (not demo seed) |

Application secrets (`POSTGRES_PASSWORD`, DB role passwords, `JWT_SECRET_KEY`, `AI_S2S_BEARER_TOKEN`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY`) should live **on EC2** in `/opt/supportflow/deploy/.env` (root:root 0600), or in AWS SSM Parameter Store (SecureString) read at deploy time. Do not ship them through Actions logs or bake them into images.

### 5.5 Variables

`AWS_REGION=ap-southeast-2`, `EC2_INSTANCE_ID`, `DEPLOY_ENV=production`, `PUBLIC_ORIGIN=https://[REDACTED_DOMAIN]`, `STORAGE_ENDPOINT`, `STORAGE_BUCKET`, `STORAGE_REGION=auto`, `GHCR_NAMESPACE=ghcr.io/supportflow-ai`, `DEPLOY_PATH=/opt/supportflow/deploy`.

### 5.6 Image naming and tagging

| Image | Source repo |
|---|---|
| `ghcr.io/supportflow-ai/servicedesk-api` | backend |
| `ghcr.io/supportflow-ai/servicedesk-worker` | backend |
| `ghcr.io/supportflow-ai/servicedesk-database` | backend (migrator) |
| `ghcr.io/supportflow-ai/servicedesk-web` | web |
| `ghcr.io/supportflow-ai/ai-service` | AI |
| (recommended) `ghcr.io/supportflow-ai/supportflow-gateway` | infra (NGINX + config baked in) |

Tagging: `sha-<full 40-char commit>`, immutable, never overwritten, never `latest` in production. Deployment always references `image@sha256:<digest>`. API/Worker/Database must come from the same backend SHA (already enforced by `assemble_release.py`) ✅. Both API instances use the same `${API_IMAGE}` ✅.

---

## Section 6 — EC2 Compatibility

### 6.1 Docker Compose compatibility
- The release file uses `pull_policy`, `depends_on.condition: service_completed_successfully`, and a project name with interpolation, so it needs **Docker Compose v2 ≥ 2.20** (deploy README states the same). The EC2 Docker/Compose versions are NOT VERIFIED; check read-only with `docker compose version` once the instance is legitimately started.
- Architecture: GitHub-hosted runners build `linux/amd64`, matching EC2 x86_64 ✅. Multi-arch is not needed.
- `nginx -t` with the authoritative config succeeds only when upstream hostnames resolve (N3 below). This is fine under Compose because the gateway starts after the APIs are healthy. To avoid crash-loops if an API container is removed, consider `resolver [REDACTED_IP]` with variables.

### 6.2 PostgreSQL compatibility and safe strategy

**Step 0 (read-only, on EC2, when authorized):** identify the existing PG container's image (`postgres:16-alpine` vs Debian), the exact minor version, the volume name/mountpoint and `PG_VERSION`.

**First deployment (recommended): stay on PG16.**
```yaml
# production compose (sketch, not applied)
services:
  postgres:
    image: postgres:16.X-alpine@sha256:<digest>   # SAME family as existing (alpine vs debian!)
    volumes: [ "pgdata:/var/lib/postgresql/data" ]
volumes:
  pgdata:
    external: true
    name: <existing EC2 volume name>               # never let compose create a new one
```

**Later upgrade to PG17 + pgvector (only when the backend actually needs `vector`):**
1. Announce a maintenance window and stop api-1, api-2 and worker.
2. Run `pg_dumpall --globals-only` + `pg_dump -Fc servicedesk` from the PG16 container. Copy off-host and verify with `pg_restore --list`.
3. Create a **new** volume `supportflow-production-pg17-data` and start `pgvector/pgvector:pg17@sha256:…` on it.
4. Restore globals and the dump. Run `CREATE EXTENSION IF NOT EXISTS vector;` (via an EF migration, owned by the backend).
5. Run `ANALYZE`, compare row counts and checksums, and run the backend `check-production`.
6. Point Compose at the new volume and deploy. **Keep the PG16 volume untouched** for N days as the rollback path.
7. Alternative: `pg_upgrade` via a dedicated upgrade image on a *copy* of the volume. More complex; dump/restore is recommended at this data size (NOT VERIFIED).

Never mount the PG16 directory into PG17, and never switch alpine ↔ debian on the same directory without a REINDEX or dump/restore.

### 6.3 Existing directory compatibility

| EC2 path (historical) | Fit with GHCR model |
|---|---|
| `/opt/supportflow/src/{backend,frontend,ai-service,infra}` | Not needed for build. Only `infra` (pinned) is needed for config, unless the gateway config is baked into an image. Do not rename (`compose.system.yml` contexts would not resolve anyway, INF-19). |
| `/opt/supportflow/deploy` | Use for `.env` (0600), `compose.production.yml`, `releases/<id>/images.env`, `current`/`previous` pointers. |
| `/opt/supportflow/artifacts` | Release evidence (`release.json`). |
| `/opt/supportflow/backups` | `pg_dump` output; must also be copied off-host. |

### 6.4 Environment variables (production contract, proposed)

| Variable | Consumers | Notes |
|---|---|---|
| `DEPLOY_ENV=production` | compose | project/network naming (do not rename volumes; use `external`) |
| `POSTGRES_PASSWORD` (+ role-specific DB passwords) | postgres, migration | secret |
| `RUNTIME_DATABASE_CONNECTION_STRING`, `MIGRATION_DATABASE_CONNECTION_STRING` | api/worker, migration | secret (INF-10) |
| `JWT_SECRET_KEY` (≥32 bytes), `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_EXPIRY_MINUTES` | api-1, api-2 | secret + canonical values (INF-21) |
| `AI_S2S_BEARER_TOKEN` (≥32 chars), `Ai__Enabled=true` | api, worker, ai-service | secret (INF-09) |
| `STORAGE_ENDPOINT`, `STORAGE_PUBLIC_ENDPOINT`, `STORAGE_REGION`, `STORAGE_BUCKET`, `STORAGE_USE_SSL=true`, `STORAGE_ACCESS_KEY_ID`, `STORAGE_SECRET_ACCESS_KEY` | **api-1, api-2, worker only** | R2 (INF-03). Never to ai-service, web or gateway. |
| `ReverseProxy__KnownNetworks__0` | api-1, api-2 | INF-08 |
| `AllowedOrigins__0=https://[REDACTED_DOMAIN]` | api | same-origin today; set explicitly anyway |
| `API_IMAGE`, `WORKER_IMAGE`, `DATABASE_IMAGE`, `WEB_IMAGE`, `AI_IMAGE` | compose | from `releases/<id>/images.env` (digests) |

### 6.5 Network and port requirements
- **Inbound:** 443/tcp (HTTPS) and 80/tcp (ACME + redirect), plus 22/tcp only from admin IPs, or none if using SSM.
- **Outbound:** `ghcr.io`, `pkg-containers.githubusercontent.com` (layers), `<account>.r2.cloudflarestorage.com`, Let's Encrypt ACME, OS updates.
- **Internal:** a single bridge network with a fixed subnet. No host ports for PG, API, AI or worker.

### 6.6 Backup strategy
See INF-17. Minimum before the first deploy: a full `pg_dump -Fc` of the existing PG16 database, copied off-host, with a verified restore into a scratch container. Plus an EBS snapshot (AWS Admin).

### 6.7 Deployment prerequisites
1. P0 fixes merged to `dev` and infra CI green on `dev`.
2. Backend R2-compatible upload merged, then publish run executed (digests recorded).
3. `releases/<id>/` PR merged in infra.
4. R2 bucket, token, CORS and lifecycle created (Cloudflare account owner).
5. DNS A/AAAA for `[REDACTED_DOMAIN]` pointing at the EC2 Elastic IP (the historical public IP may change when a stopped instance is started without an EIP, NOT VERIFIED). TLS certificate is obtainable.
6. EC2: Docker + Compose ≥ 2.20, `/opt/supportflow/deploy/.env` populated (0600), existing PG volume identified, backup taken.
7. GitHub `production` environment with reviewers. Package read access granted to infra. AWS OIDC role or SSH key configured.

---

## Section 7 — Security Findings

| Area | Findings | Status |
|---|---|---|
| Secrets in Git | INF-15: random-looking values in `deploy/.env.example` / `deploy/example.env` L12, L16, L26, L35; local creds in runbook L33; hard-coded demo password in smoke scripts. **No `.env` files tracked** (`.gitignore:4-10` ✅). Never-committed `.pem`/`.key` files ✅. | FAIL, rotate if ever used |
| Weak defaults | `docker-compose.yml:21,42-43` (local only, bound to [REDACTED_IP]) | Acceptable locally |
| Network exposure | PG not published in release ✅; MinIO storage listener on [REDACTED_IP]:9000 (remove, INF-02); gateway [REDACTED_IP]:80 with no TLS (INF-05); SG NOT VERIFIED (INF-25) | FAIL (TLS) |
| NGINX | Authoritative config blocks `/internal` ✅, no Swagger ✅, `server_tokens off` ✅; missing HSTS/CSP (INF-23); `/health` details public (INF-22); CI uses a weaker config (INF-07) | PARTIAL |
| Swagger | Disabled outside Development in backend `Program.cs:134-139` ✅; production env set to `Production` ✅; `deploy/nginx` routes `/swagger` (INF-07) | PASS in release |
| Internal endpoints | No `/internal` routes exist in backend `origin/dev`; AI service only reachable on the internal network with a bearer token ✅ | PASS |
| Container users | API/Worker/DB `$APP_UID` ✅, AI `app` ✅, MinIO 10001 ✅; NGINX master root (INF-28) | PASS / P2 |
| Docker socket | No `/var/run/docker.sock` mounts in any file ✅ | PASS |
| Resource limits | None (INF-12) | FAIL |
| Restart policies | `unless-stopped` on all long-running release services ✅; one-shot jobs `no` ✅ | PASS |
| DB privileges | Runtime uses superuser (INF-10) | FAIL |
| Registry credentials | Not yet designed; recommendation in 5.3 (ephemeral read-only) | NOT VERIFIED |
| Storage access | Backend-only credentials ✅ (design); AI receives none ✅; R2 token must be bucket-scoped; bucket private; CORS restricted to the production origin | NOT VERIFIED (R2 not set up) |
| Rate limiting | Ineffective behind proxy (INF-08) | FAIL |
| Volume permissions | Named volumes, default root-owned on host; `.env` must be 0600 (documented in deploy README ✅) | NOT VERIFIED on EC2 |

---

## Section 8 — Rollback Strategy

### 8.1 Image digest rollback
- Each deploy writes `/opt/supportflow/deploy/releases/<release-id>/images.env` (digests only) and moves the symlinks: `previous ← current`, `current ← <release-id>`.
- Rollback command (sketch; not executed):
  ```bash
  docker compose -p supportflow-production \
    --env-file /opt/supportflow/deploy/.env \
    --env-file /opt/supportflow/deploy/releases/previous/images.env \
    -f compose.production.yml up -d --wait --no-deps api-1 api-2 worker ai-service web gateway
  ```
- **Never rebuild old source** for a rollback. Previous digests remain in GHCR (do not enable package retention policies that delete `sha-*` versions still referenced by `releases/`).
- Do **not** run the `migration` service during a rollback.

### 8.2 Database migration considerations
- EF Core `Down()` methods are not a reliable production rollback, and none are invoked by the tooling (`ServiceDesk.Database` supports `migrate`, `seed-roles`, `seed-demo`, `bootstrap-admin`, `check-production` only, no downgrade).
- Adopt **expand → migrate → contract**. Release N+1 may only add nullable columns/tables or new indexes, so release N keeps working on the N+1 schema. Destructive changes (drop/rename) ship one release later.
- Every release manifest records `migration` (latest migration ID). The deploy job compares it to `__EFMigrationsHistory`. If a rollback target expects an *older* latest migration and N+1 contained a non-backward-compatible change, image rollback is **not allowed**; use a DB restore instead.
- The pre-migration dump (INF-11) is the recovery point for a failed or destructive migration. Restoring it **loses writes** made after the dump, so the business owner must decide.

### 8.3 Recovery procedure
1. **Health or smoke fails after deploy:** the automatic app-image rollback runs (8.1). Verify `/health/ready` and smoke again. Open an incident.
2. **Migration job fails:** the old app containers keep running if the workflow uses `run --rm migration` before `up`. Inspect logs (no credentials are logged, per `ServiceDesk.Database/Program.cs:14,43-48`). The DB may be partially migrated: EF runs each migration in a transaction where possible, but this is NOT VERIFIED for every migration. Decide between fix-forward and restoring the pre-migration dump.
3. **Data corruption or destructive migration:** stop api, worker and gateway. Restore the pre-migration dump into a **new** volume, switch Compose to it, start the previous images and keep the damaged volume for forensics.
4. **Host loss:** new EC2 from AMI or user-data, then restore the latest off-host dump, deploy `releases/current`, and switch DNS/EIP.

---

## Section 9 — Prioritized Remediation Plan

| ID | Priority | File | Required Change | Dependency | Test | Risk |
|----|----------|------|----------------|------------|------|------|
| INF-06 | P0 | `.github/workflows/ci.yml` | Trigger on `dev` push/PR; make jobs required checks | Org/repo admin for branch protection | PR to `dev` runs all jobs | Low |
| INF-01 | P0 | `deploy/compose.release.yml` → `compose.production.yml`; `compose.yaml` | One production file; others local/CI-only | — | Compose config test + smoke on the same file | Medium |
| INF-04 | P0 | production compose | PG16 same image family, pinned; `external: true` existing volume; pre-flight `PG_VERSION` check | Read-only EC2 inspection (AWS Admin) | Pre-flight script test; restore drill | **High** (data) |
| INF-02 | P0 | production compose, `nginx/conf.d/default.conf` | Remove MinIO, minio-init, minio volume, :9000 listener and `depends_on` | INF-03 | Unit test: no MinIO in production config | Low |
| INF-03 | P0 | backend storage adapter + options; production compose | Presigned PUT; region/SSL/path-style options; R2 env contract to api/worker only | Backend PR; Cloudflare bucket, token, CORS, lifecycle | Disposable R2 contract test; MinIO PUT integration test | **High** (uploads) |
| INF-05 | P0 | `nginx/conf.d/default.conf`, production compose | TLS 443, redirect, HSTS, cert mounts or Cloudflare origin cert | DNS + cert issuance | `nginx -t` with test certs; post-deploy curl checks | Medium |
| INF-07 | P1 | `deploy/nginx/nginx.conf`, `compose.yaml` | Single authoritative gateway config; remove `/swagger` route | INF-01 | `gateway_routing_test.py` in CI | Low |
| INF-08 | P1 | production compose, `nginx/conf.d/default.conf` | Fixed subnet + `ReverseProxy__KnownNetworks__0`; edge sets X-Forwarded-For | INF-01 | Rate-limit partition smoke | Low |
| INF-09 | P1 | production compose; AI `ci.yml` | `Ai__Enabled=true`; explicit AI image target | AI team decision | Classification smoke | Low |
| INF-10 | P1 | production compose; DB roles | Separate runtime/migration roles + connection strings; run `check-production` | Backup first | Privilege integration test | Medium |
| INF-11 | P1 | `deploy-production.yml` | Pre-migration dump, `run --rm migration`, then `up --no-deps` | INF-17 | Upgrade-path migration test | Medium |
| INF-14 | P1 | `.github/workflows/ci.yml` | GitHub App token or GHCR-image-based smoke | Org Owner (App) | CI run | Low |
| INF-13 | P1 | `.github/workflows/ci.yml` | Smoke on production file, Production env, AI, real upload | INF-01, INF-03, INF-14 | The smoke job | Medium |
| INF-15 | P1 | `deploy/.env.example`, `deploy/example.env`, runbook, smoke scripts | Placeholders only; rotate if used; gitleaks | Ops to confirm usage | gitleaks job | Low |
| INF-16 | P1 | `sources.lock.json`, `releases/` | Release manifest committed per release; digest existence check | Publish runs | Manifest validation test | Low |
| INF-17 | P1 | ops scripts/docs | Scheduled dumps + off-host copy + EBS snapshots + restore drill | AWS Admin (S3/IAM/snapshots) | Restore drill | Medium |
| INF-18 | P1 | `deploy-production.yml`, EC2 layout | `current`/`previous` release pointers + automated image rollback | INF-11, INF-16 | Staging rollback rehearsal | Medium |
| INF-12 | P1 | production compose | Healthchecks for all services, memory limits, `no-new-privileges` | Instance sizing | Config unit test | Low |
| INF-19 | P2 | production compose, gateway | Pin infra config (gateway image or pinned checkout); mark `compose.system.yml` local | INF-01 | Deploy verifies infra commit | Low |
| INF-21 | P2 | production compose | Canonical JWT issuer/audience; shorter expiry | Check historical EC2 values | Unit test on JWT keys | Low (forces re-login) |
| INF-22 | P2 | `nginx/conf.d/default.conf` | Public only `/health/live`, `/health/ready` | — | Routing test | Low |
| INF-23 | P2 | `nginx/conf.d/default.conf` | HSTS, CSP, Permissions-Policy; drop X-XSS | INF-05, INF-03 (CSP origin) | Header test | Low |
| INF-24 | P2 | production compose, Dockerfiles | Digest-pin PG/NGINX; pin web runtime; pin mc | — | Unit test rejecting unpinned images | Low |
| INF-25 | P2 | AWS SG | 80/443 only; SSH restricted or SSM | AWS Admin | External port scan | Low |
| INF-26 | P2 | templates, READMEs | Remove duplicates; document the single flow | INF-01 | — | Low |
| INF-27 | P2 | app repo workflows | Push the tested build | — | Digest comparison | Low |
| INF-28 | P2 | web Dockerfile, gateway | Unprivileged NGINX | — | User check | Low |
| INF-20 | P2 | docs/ADRs | Correct .NET version (10) | — | — | None |

---

## Section 10 — Deployment Readiness Checklist

| Item | Status | Evidence |
|---|---|---|
| Deployment branch is `dev` | PASS | `git branch --show-current` |
| Working tree clean (tracked files) | PASS | `git status`, `git diff` empty |
| Single authoritative production Compose | FAIL | INF-01 |
| All Compose files syntactically valid | PASS | C1–C5, C7 exit 0 |
| Release Compose requires digests (no tags) | PASS | C6 fails without image vars; unit test `test_application_services_have_no_sibling_build_context` |
| EC2 builds no source | PASS (release file) / FAIL (system file) | `compose.release.yml` has no `build:`; `compose.system.yml` builds |
| Two API instances with identical image | PASS | `api-1`/`api-2` both `${API_IMAGE}` |
| Migration runs before app and failure blocks app | PASS | `depends_on … service_completed_successfully` |
| Pre-migration backup | FAIL | INF-11 |
| No MinIO in production | FAIL | INF-02 |
| R2 configured and compatible | FAIL | INF-03 |
| AI service has no storage credentials | PASS | release `ai-service` env |
| Backend owns attachment authorization | PASS (design) | `GenerateAttachmentUploadUrlUseCase` |
| PostgreSQL version consistent with EC2 (PG16) | FAIL | INF-04 (`compose.yaml` pg17) |
| Existing PG volume reused, not recreated | FAIL | INF-04 (new volume name) |
| pgvector required at runtime | NOT APPLICABLE | Backend `origin/dev` has no vector usage |
| HTTPS | FAIL | INF-05 |
| `/internal` blocked at gateway | PASS (release config) / FAIL (CI config) | INF-07 |
| Swagger not public | PASS | Production env + no route in authoritative config |
| Security headers | PARTIAL → FAIL | INF-23 |
| No PG/AI/API host ports in production | PASS | `config --format json` ports |
| Healthchecks on all services | FAIL | INF-12 |
| Resource limits | FAIL | INF-12 |
| Restart policies | PASS | `unless-stopped` |
| Non-root app containers | PASS | Dockerfiles |
| No Docker socket mounts | PASS | grep of all Compose files |
| No tracked `.env` | PASS | `.gitignore`, `git ls-files` |
| No secret-like values in tracked files | FAIL | INF-15 |
| Infra CI on `dev` | FAIL | INF-06 |
| App repos publish only after tests | PASS | `needs:` in publish jobs |
| GHCR images for release exist | NOT VERIFIED | No GHCR auth during audit |
| publish.yml / deploy-production.yml | FAIL | Missing (INF-06) |
| Production approval gate | FAIL | No environment configured (NOT VERIFIED in GitHub settings) |
| Rollback by digest | FAIL | INF-18 |
| Backup/restore tested | FAIL | INF-17 |
| JWT consistent within stack | PASS | api-1 == api-2 |
| JWT canonical across files | FAIL | INF-21 |
| Forwarded headers trusted | FAIL | INF-08 |
| AI enabled in production | FAIL | INF-09 |
| EC2 Docker/Compose versions | NOT VERIFIED | EC2 off-limits |
| EC2 SG / DNS / EIP | NOT VERIFIED | EC2 off-limits |
| Directory layout compatible | PASS (release) | Release needs only infra config + env |

---

## Section 11 — Final Recommendation

**Can the current `dev` branch be deployed?** **No.** Deploying `deploy/compose.release.yml` as-is would start a stack with MinIO instead of R2, no TLS, AI disabled, a shared login rate-limit bucket, and very likely a brand-new empty PostgreSQL volume. Deploying `compose.yaml` would try PG17 against PG16 data.

**What must be fixed first (in order):**
1. INF-06: run infra CI on `dev`.
2. INF-01 + INF-04: one production Compose file pinned to PG16 (same image family) on the existing external volume, with a pre-flight check.
3. INF-03 + INF-02: backend presigned PUT + R2 options, then remove MinIO from production.
4. INF-05: TLS on the gateway.
5. INF-11 / INF-17 / INF-18: backup → migrate → deploy → rollback workflow (`deploy-production.yml`).
6. Then the P1 items INF-07 through INF-16, before go-live.

**Requires Organization Owner (GitHub / Cloudflare account):**
- Branch protection and required checks on `dev` for all repos; `production` environment with reviewers and branch restriction.
- GHCR package settings: grant the infra repo Actions **read** access on the 5 packages; confirm org package policies; keep packages private.
- Create a GitHub App (or machine user) for cross-repo read, if source checkout in infra CI is kept.
- Cloudflare: create the private R2 bucket, a bucket-scoped API token, CORS and the lifecycle rule.
- Decide whether to rotate the values in `deploy/.env.example` (INF-15) and whether Git history rewriting is acceptable (not recommended; rotate instead).

**Requires AWS Administrator:**
- Start the EC2 instance (when authorized) and perform read-only inspection: PG image/version/volume name, Docker/Compose versions, existing `.env` JWT issuer.
- Elastic IP and DNS for `[REDACTED_DOMAIN]`; Security Group 80/443 (+22 restricted, or SSM).
- IAM role for GitHub OIDC → SSM Run Command (preferred over SSH keys).
- EBS snapshot policy; S3 bucket (ap-southeast-2) for off-host DB dumps; SSM Parameter Store for secrets (optional).

**Can be implemented by the Developer:**
- All infra repo changes: compose consolidation, NGINX TLS, headers, health, forwarded headers, healthchecks, limits, CI triggers, smoke, gitleaks, templates, docs, `deploy-production.yml`, backup and rollback scripts, release manifests.
- Backend: R2-compatible presigned PUT, storage options (region/SSL/path-style), DB role split with `check-production`, JWT defaults review.
- AI: explicit image target; confirm the `rule` provider for production.
- App workflows: publish the tested build (INF-27).

---

## Appendix A — Tests and validation executed

| ID | Command (summary) | Result |
|---|---|---|
| G1 | `git status / branch / log / rev-parse / remote -v / diff / ls-files` | Executed. See Section 2. |
| C1 | `docker compose --env-file example.env -f docker-compose.yml config --quiet` | PASS (exit 0) |
| C2 | `docker compose --env-file deploy/example.env -f deploy/compose.system.yml config --quiet` | PASS |
| C3 | `docker compose --env-file .env.local.example -f compose.yaml -f compose.local.yaml config --quiet` | PASS |
| C4 | `… -f compose.yaml config --quiet` | PASS |
| C5 | `DEPLOY_ENV=production` + synthetic digests, `-f deploy/compose.release.yml config --quiet` | PASS |
| C6 | Release config without image variables (negative test) | Expected FAIL (exit 1: required `*_IMAGE` missing). Confirms digests are mandatory. |
| C7 | `tests/integration/compose.minio.yml config --quiet` with synthetic vars | PASS |
| C8 | Release `config --format json`: ports, healthchecks, limits inspection | Executed. Gateway [REDACTED_IP]:80 + [REDACTED_IP]:9000; no limits; no healthcheck on gateway/web/worker/ai-service/migration/minio-init. |
| N1 | `nginx -t` (nginx:1.27-alpine, `--network none`, `--add-host` for upstreams) on `nginx/nginx.conf` + `nginx/conf.d` | PASS |
| N2 | `nginx -t` (nginx:alpine) on `deploy/nginx/nginx.conf` | PASS |
| N3 | `nginx -t` on authoritative config without upstream hosts | FAIL as expected (`host not found in upstream "api-1:8080"`). Documents the startup DNS dependency. |
| U1 | `python -m unittest discover -s tests/unit -v` | PASS: 18 tests, 0 failures |
| S1 | `sh -n scripts/init_minio_buckets.sh`, `sh -n scripts/wait_for_services.sh`, `bash -n deploy/smoke/smoke-test.sh` | PASS |
| Y1 | PyYAML/JSON parse of all Compose, workflow and JSON files | PASS |
| P1 | `py_compile` of `run_smoke_tests.py`, `gateway_routing_test.py`, `assemble_release.py` | PASS |
| X1 | Source lock SHAs exist and are ancestors of `origin/dev` in sibling repos | PASS (exist, on dev), but stale: backend −17, web −15, AI −8 commits |

Side effects: Python created `__pycache__/` directories (git-ignored). Docker may have pulled the `nginx:1.27-alpine` / `nginx:alpine` images locally. Containers were run with `--rm --network none` and only executed `nginx -t`.

## Appendix B — Tests NOT run

| Test | Reason |
|---|---|
| `tests/integration` (real MinIO) | NOT RUN. Builds MinIO and `mc` from GitHub source inside Docker (network-heavy, long), and is irrelevant to production storage (R2). It is disposable and allowed, but was deferred. |
| Infra CI `smoke` (full stack) | NOT RUN. Builds and starts the entire application stack. |
| `tests/smoke/gateway_routing_test.py`, `scripts/run_smoke_tests.py`, `deploy/smoke/smoke-test.sh` | NOT RUN. They need a running stack. |
| Backend, web and AI unit/integration suites | NOT RUN. Out of the infra audit's static scope; they run in their own CI. |
| shellcheck / hadolint | NOT RUN. Tools not installed. |
| GHCR digest existence / pull | NOT RUN. `gh` not authenticated; packages are private. |
| Cloudflare R2 compatibility (presigned PUT/POST, CopyObject If-Match, region) | NOT RUN. No R2 credentials (and none should be created during this audit). |
| EC2 Docker/Compose versions, volumes, SG, DNS | NOT RUN. EC2 access forbidden. |
| PostgreSQL backup/restore rehearsal, migration upgrade path | NOT RUN. Requires data and running PG. |

No unexecuted test is reported as PASS.
