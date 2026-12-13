# Release evidence — rc-20261213-01

## Các commit nguồn đã phát hành

- Backend: `496019f0fb6ca71eef092083cf58fa3705719423` (`main`, `dev`; `staging` đồng bộ tại `200085e1df830d47fed657f60d53465dce80958e`)
- Web: `a3fe9128187062238f9213c0b06fec85bfaf85f4` (`main`, `dev`, `staging`)
- AI Service: `70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247` (`main`, `dev`, `staging`)

## Bằng chứng GitHub Actions

- Backend workflow run: https://github.com/supportflow-ai/ai-it-service-desk/actions/runs/49055247952
  - Event: `workflow_dispatch` (`run_r2_live=true`, `publish_images=true`); branch: `main`; conclusion: `success`.
  - Job `backend` (unit, architecture, PostgreSQL integration, Docker builds, AI contract v1): `success`.
  - Job `Cloudflare R2 live compatibility tests` (`R2Live` trên bucket kiểm thử thật): `success`.
  - Publish jobs cho API, Worker và Database: tất cả `success`.
  - Digest evidence artifacts: `ghcr-servicedesk-api-496019f0fb6ca71eef092083cf58fa3705719423`, `ghcr-servicedesk-worker-496019f0fb6ca71eef092083cf58fa3705719423`, `ghcr-servicedesk-database-496019f0fb6ca71eef092083cf58fa3705719423`, `ai-contract-v1-496019f0fb6ca71eef092083cf58fa3705719423`.
- Web workflow run: https://github.com/supportflow-ai/ai-it-service-desk-web/actions/runs/49056553182
  - Event: `workflow_dispatch` (`publish_images=true`); branch: `main`; conclusion: `success`.
  - Job `frontend` (`contract:check`, `lint`, `typecheck`, `build`, `npm test`, Playwright `test:e2e`, `docker build`): `success`.
  - Publish job `servicedesk-web`: `success`.
  - Digest evidence artifact: `ghcr-servicedesk-web-a3fe9128187062238f9213c0b06fec85bfaf85f4`.
- AI Service workflow run: https://github.com/supportflow-ai/ai-service/actions/runs/48725389073
  - Event: `workflow_dispatch` (`publish_images=true`); branch: `main`; conclusion: `success`.
  - Chất lượng mã, smoke Docker và phát hành image bất biến: `success` (cũng đã chạy CI xanh trên `dev` `49053155695` và `staging` `49053155739`).
  - Digest evidence artifact: `ghcr-ai-service-70e2b15c2ce0b8b25c4ff368d1f9ee60ef3ab247`.

## Tham chiếu image bất biến

Xem [images.env](images.env) và [release.json](release.json). Toàn bộ năm image (`servicedesk-api`, `servicedesk-worker`, `servicedesk-database`, `servicedesk-web`, `ai-service`) đều được ghim bằng digest `@sha256:...` từ đúng các nhánh `main` đã đồng bộ và kiểm chứng CI xanh.

## Phạm vi và cổng triển khai

Commit này hợp nhất `main` và `dev` của `supportflow-ai-infra`, cập nhật `sources.lock.json` và tạo manifest ứng viên `rc-20261213-01`. Cần giữ `Ai__Enabled=false` và `KnowledgeIndex__Enabled=false` khi triển khai nền tảng cơ bản trừ khi AI Service VM đã được cấu hình và nghiệm thu riêng. Việc triển khai lên Staging và Production chỉ thực hiện sau khi `Infra CI` xanh toàn bộ và các tài nguyên/bí mật ngoài Git (R2, SMTP, DB roles, TLS/DNS, EC2/SSM, Vercel) đã sẵn sàng.
