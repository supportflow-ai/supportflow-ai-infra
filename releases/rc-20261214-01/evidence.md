# Release evidence — rc-20261214-01

## Source commits

- Backend: `4574fbd8585422f71b19ab43691474df8b4bf8fd` (`main`)
- Web: `a3fe9128187062238f9213c0b06fec85bfaf85f4` (`main`)
- AI Service: `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247` (`main`)

## GitHub Actions evidence

- Backend: https://github.com/supportflow-ai/ai-it-service-desk/actions/runs/49142034245
  - Workflow `Backend quality gates`, run #262, branch `main`, conclusion `success`.
  - Backend quality gates, PostgreSQL integration, AI contract validation, API/Worker/Database image builds: `success`.
  - Cloudflare R2 live compatibility tests: `success`.
  - Publish jobs for API, Worker and Database: all `success`.
  - All three digest artifacts identify Backend source SHA `4574fbd8585422f71b19ab43691474df8b4bf8fd`.
- Web: https://github.com/supportflow-ai/ai-it-service-desk-web/actions/runs/49056553182
  - Workflow `Frontend CI`, branch `main`, source SHA `a3fe9128187062238f9213c0b06fec85bfaf85f4`, conclusion `success`.
  - Published Web digest artifact is included below.
- AI Service: https://github.com/supportflow-ai/ai-service/actions/runs/48725389073
  - Workflow `AI Service CI`, branch `main`, source SHA `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`, conclusion `success`.
  - Published AI Service digest artifact is included below.

## Immutable image references

See [images.env](images.env) and [release.json](release.json). API, Worker and Database are all built from the same Backend SHA. Web and AI Service retain the previously validated source SHAs and their matching published digests.

## Migration and AI contract

- Migration ID: `20261128152942_AddAttachmentConfirmationLease`, verified in the selected Backend source tree.
- AI contract: `contracts/ai/v1/openapi.yaml` from Backend SHA above.
- SHA-256: `ad1d93230158b9ee66c6e3d0843edafcadde97b01bd2adef62265e4cf7f16428`, matching AI Service `contract.lock.json`.

## Deployment scope and gates

This manifest is a release candidate, not a deployment approval. Staging deployment remains gated by EC2 environment checks, secret/config validation, PostgreSQL role provisioning, migration/seed verification, ClamAV signature and daemon checks, and application/storage smoke tests. Keep `AI_ENABLED=false` and `KnowledgeIndex__Enabled=false` until the separate AI VM has been deployed and accepted. Do not modify Production resources during Staging bootstrap.
