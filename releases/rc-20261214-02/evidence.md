# Release evidence — rc-20261214-02

## Source commits

- Backend: `10a026bdfb03427fafeb41a34efcd95414011281` (`main`).
- Web: `a3fe9128187062238f9213c0b06fec85bfaf85f4` (`main`), retained from the previously validated candidate.
- AI Service: `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247` (`main`), retained from the previously validated candidate.
- Infra base: `41e03735cf5a95438df1101e12c4cca664ca3ff6` (`main`).

## Backend GitHub Actions evidence

- Run: https://github.com/supportflow-ai/ai-it-service-desk/actions/runs/49278328525
- Workflow: `Backend quality gates`, run #270, event `workflow_dispatch`, branch `main`, conclusion `success`.
- Source SHA: `10a026bdfb03427fafeb41a34efcd95414011281`; merge commit for PR #115 from `dev`.
- Backend build, unit/architecture/offline compatibility tests, PostgreSQL integration tests, AI contract validation, and API/Worker/Database image builds: all `success`.
- Cloudflare R2 live compatibility tests against the dedicated R2 test bucket: `success`; TRX count verification and sensitive-value scrubbing: `success`.
- Immutable image publish jobs for API, Worker and Database: all `success`.
- Workflow definition sets BuildKit `provenance: mode=max` and `sbom: true` for each published image.
- Digest artifacts from this run:
  - API artifact `16748402693`: `ghcr.io/supportflow-ai/servicedesk-api@sha256:d091537fbe973396aa5022667f752791623982569690e74a362ad37888fe8ea7`.
  - Worker artifact `16747607865`: `ghcr.io/supportflow-ai/servicedesk-worker@sha256:e97a1dee37ca07540b1c37403c6672886081803666dfe50b8d684ed9b5131130`.
  - Database artifact `16747556906`: `ghcr.io/supportflow-ai/servicedesk-database@sha256:acc6d1e6fb42aee873fb498e373da66574c671c2f98fcdedeef817965e68c436`.
- Each digest artifact JSON identifies Backend source SHA `10a026bdfb03427fafeb41a34efcd95414011281`.
- Migrator Dockerfile at this source SHA installs `libgssapi-krb5-2` in the runtime image.

## Web and AI Service evidence retained from rc-20261214-01

- Web workflow: https://github.com/supportflow-ai/ai-it-service-desk-web/actions/runs/49056553182
  - Source SHA `a3fe9128187062238f9213c0b06fec85bfaf85f4`, previously validated published digest retained unchanged.
- AI Service workflow: https://github.com/supportflow-ai/ai-service/actions/runs/48725389073
  - Source SHA `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`, previously validated published digest retained unchanged.
- This candidate updates only the Backend source/images; it does not claim a new Web or AI Service build.

## Migration and AI contract

- Migration ID: `20261128152942_AddAttachmentConfirmationLease`, latest migration in the selected Backend source tree.
- AI contract: `contracts/ai/v1/openapi.yaml` from Backend SHA above.
- SHA-256: `ad1d93230158b9ee66c6e3d0843edafcadde97b01bd2adef62265e4cf7f16428`, independently computed from the run's `ai-contract-v1` artifact and unchanged from the previously validated AI contract lock.

## Deployment scope and gates

This manifest is a release candidate, not a deployment approval. Staging remains gated by EC2 environment/volume verification, a verified recoverable PostgreSQL backup together with the corresponding object-storage recovery point, least-privilege PostgreSQL role provisioning, migration/seed verification, ClamAV readiness, and API/Worker/storage smoke tests. Preserve the existing Staging PostgreSQL volume and data. Do not modify Production resources during Staging bootstrap. Keep `AI_ENABLED=false` and `KnowledgeIndex__Enabled=false` until the separate AI VM has been deployed and accepted.
