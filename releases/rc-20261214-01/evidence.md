# Release evidence — rc-20261214-01

## Source commits

- Backend: `5bea6b9433109e4511d804402effeeca2c46a94c` (`main`)
- Web: `a3fe9128187062238f9213c0b06fec85bfaf85f4` (`main`)
- AI Service: `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247` (`main`)

## GitHub Actions evidence

- Backend: https://github.com/supportflow-ai/ai-it-service-desk/actions/runs/49231623488
  - Workflow `Backend quality gates`, run #265, event `workflow_dispatch`, branch `main`, conclusion `success`.
  - Source SHA: `5bea6b9433109e4511d804402effeeca2c46a94c`.
  - Backend build, unit tests, architecture tests, offline compatibility tests, PostgreSQL integration tests, AI contract validation, and API/Worker/Database image builds: `success`.
  - Cloudflare R2 live compatibility tests against the dedicated R2 test bucket: `success`; TRX verification and sensitive-value scrubbing: `success`.
  - Immutable image publish jobs for API, Worker and Database: all `success`.
  - Digest artifacts:
    - API artifact `16725571161`: `ghcr.io/supportflow-ai/servicedesk-api@sha256:8da93b394f9666ab71790061e728ff44f16cca6d1fa9d23a60fc373e25a2c510`.
    - Worker artifact `16725162184`: `ghcr.io/supportflow-ai/servicedesk-worker@sha256:8443efb92ba65bec9a169dfa6f43ae1f6d2bdc5292742396c6cd910c464861fa`.
    - Database artifact `16724972705`: `ghcr.io/supportflow-ai/servicedesk-database@sha256:c4856619e487d4d658945dd769808b5e16fc9e04552b793e6ea7122fad7ee154`.
  - Each digest artifact JSON identifies Backend source SHA `5bea6b9433109e4511d804402effeeca2c46a94c`.
- Previous Backend run #262 and #264 are superseded for this Backend source/image set by run #265.

- Web: https://github.com/supportflow-ai/ai-it-service-desk-web/actions/runs/49056553182
  - Workflow `Frontend CI`, branch `main`, source SHA `a3fe9128187062238f9213c0b06fec85bfaf85f4`, conclusion `success`.
  - Published Web digest artifact is retained below.
- AI Service: https://github.com/supportflow-ai/ai-service/actions/runs/48725389073
  - Workflow `AI Service CI`, branch `main`, source SHA `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`, conclusion `success`.
  - Published AI Service digest artifact is retained below.

## Immutable image references

See [images.env](images.env) and [release.json](release.json).

- API, Worker and Database use immutable digests published by Backend run #265 from the same Backend source SHA.
- Web and AI Service retain their previously validated source SHAs and matching published digests.

## Migration and AI contract

- Migration ID: `20261128152942_AddAttachmentConfirmationLease`, verified in the selected Backend source tree.
- AI contract: `contracts/ai/v1/openapi.yaml` from Backend SHA above.
- SHA-256: `ad1d93230158b9ee66c6e3d0843edafcadde97b01bd2adef62265e4cf7f16428`, matching AI Service `contract.lock.json`.

## Deployment scope and gates

This manifest is a release candidate, not a deployment approval. Staging deployment remains gated by EC2 environment checks, secret/config validation, PostgreSQL role provisioning, migration/seed verification, ClamAV signature and daemon checks, and application/storage smoke tests. Keep `AI_ENABLED=false` and `KnowledgeIndex__Enabled=false` until the separate AI VM has been deployed and accepted. Do not modify Production resources during Staging bootstrap.
