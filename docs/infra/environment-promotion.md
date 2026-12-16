# Environment promotion policy

## Branch promotion

1. Developers open all implementation PRs against `dev`.
2. `Infra CI` validates every PR/push to `dev`. Only after it passes may an operator open a promotion PR `dev → staging`.
3. PR/push to `staging` runs `Staging CI`. A passing staging check and at least one human approval are required for `staging → main`.
4. `main` is production source. A push to main validates and prepares a release but must not deploy. Production deployment is manual and guarded by the GitHub `production` Environment required reviewers.

## Backend environments

Staging and Production are separate Backend runtime environments: independent EC2 targets, Compose projects, databases, Cloudflare R2 buckets/tokens, JWT secrets/issuer/audience, environment variables and immutable Backend image digests.

## Shared AI runtime

AI Service is deployed exactly once on a dedicated shared EC2:
- single Compose project `supportflow-ai-shared`;
- one approved immutable `SHARED_AI_IMAGE` digest;
- private/WireGuard-only listener (never public port 8000);
- one centrally managed service credential available to both Backend environments;
- Backend Staging and Production consume the same AI endpoint and image; neither Backend promotion rebuilds or redeploys AI.

AI releases must be separately built, evaluated, approved, and rolled out to the shared EC2. Backend release manifests must reference the approved shared AI digest, not a staging-specific AI tag.

## GitHub settings still required

Workflow YAML alone cannot enforce branch protection. Configure in repository Settings:
- `dev`: require PR and Infra CI status; disable force push.
- `staging`: require PR, Staging CI status, one approval; disable force push.
- `main`: require PR from staging, Staging CI status (and any production validation), one approval; disable force push.
- GitHub Environment `production`: enable Required reviewers.
- AWS OIDC role trust policies: scope Staging, Production and shared-AI deploy roles to the intended GitHub Environment/branch and least privilege.
