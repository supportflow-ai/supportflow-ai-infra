# Release evidence — rc-20261211-01

## Published source revisions

- Backend: `0d3c85f91fa92fde1eb2ea56040a1f9569feac83`
- AI Service: `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`
- Web: `e5f68f4fd6319ed10d3ede965fa5fbb5bb8307c5` (existing published digest retained; Web was not rebuilt in these runs).

## GitHub Actions

- Backend workflow run: https://github.com/supportflow-ai/ai-it-service-desk/actions/runs/48725366052
  - Event: `workflow_dispatch`; branch: `dev`; conclusion: `success`.
  - Publish jobs for API, Worker and Database: all `success`.
  - Digest evidence artifacts: `ghcr-servicedesk-api-0d3c85f91fa92fde1eb2ea56040a1f9569feac83`, `ghcr-servicedesk-worker-0d3c85f91fa92fde1eb2ea56040a1f9569feac83`, `ghcr-servicedesk-database-0d3c85f91fa92fde1eb2ea56040a1f9569feac83`.
  - Cloudflare R2 live compatibility job: `skipped`; R2 live validation is not claimed by this release evidence.
- AI Service workflow run: https://github.com/supportflow-ai/ai-service/actions/runs/48725389073
  - Event: `workflow_dispatch`; branch: `main`; conclusion: `success`.
  - Quality, Docker smoke and immutable image publish jobs: all `success`.
  - Digest evidence artifact: `ghcr-ai-service-70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`.

## Immutable image references

See [images.env](images.env) and [release.json](release.json). Backend API, Worker and Database images share the same Backend commit. AI Service image matches its recorded source commit. The Web image retains the previous release's verified digest and source lock.

## Scope and deployment gate

This commit prepares a release manifest only. It does not deploy to EC2 or run staging/production migrations, backup/restore, TLS, or end-to-end environment smoke tests. Keep `Ai__Enabled=false` and `KnowledgeIndex__Enabled=false` for the base rollout until AI acceptance is separately completed.

## Infra pull-request validation

- Initial Infra CI run: https://github.com/supportflow-ai/supportflow-ai-infra/actions/runs/48727927111
- Compose/NGINX validation and Infra R2 S3 API smoke passed. The extended Migrator smoke exposed a stale matrix override pinned to Backend `97ab0477350c309ca9f578304e56ce530d7c9899`; its Docker restore failed on known vulnerable NuGet versions (`NU1902`, `NU1903`).
- The matrix override was removed so both smoke profiles consume the Backend SHA from `sources.lock.json`. The release documentation now records this behavior. The updated PR checks must pass before merge.
