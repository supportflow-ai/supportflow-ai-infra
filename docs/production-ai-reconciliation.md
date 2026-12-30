# Production AI release reconciliation

## Purpose

The EC2-local systemd timer reconciles only
`production-ai-runtime/pending.json`. It uses the same host release locks as
deployment and calls the existing `release_decision.reconcile_host` logic.

The reconciler is intentionally conservative:

- A committed pointer is retained only after the immutable release, container,
  environment digest, health state, and Production AI smoke test are verified.
- A first-install rollback is finalized only when no Production AI container is
  running and the dedicated network remains an internal bridge.
- It never reads or changes Web aliases, Backend services, Staging resources,
  or unrelated release directories.
- Unknown phases (including `preparing` and `rolling` without a verified
  restored/committed pointer) remain pending and require manual intervention.
  The timer does not guess whether a partially applied rollout is safe to stop.

## Install on Production EC2

Run only after this change is merged to `main` and the EC2 checkout has been
fast-forwarded to the merged SHA. Do not run while a Production deployment is
active.

```bash
cd /opt/supportflow-ai-infra
git rev-parse HEAD
git status --short

sudo install -o root -g root -m 0644 \
  deploy/systemd/supportflow-production-ai-reconcile.service \
  /etc/systemd/system/supportflow-production-ai-reconcile.service
sudo install -o root -g root -m 0644 \
  deploy/systemd/supportflow-production-ai-reconcile.timer \
  /etc/systemd/system/supportflow-production-ai-reconcile.timer

sudo systemctl daemon-reload
sudo systemctl enable --now supportflow-production-ai-reconcile.timer
sudo systemctl list-timers --all supportflow-production-ai-reconcile.timer
sudo systemctl status --no-pager supportflow-production-ai-reconcile.timer
```

Do not delete or edit a pending journal to make reconciliation pass.

## Verification and operations

Check the most recent run:

```bash
sudo systemctl start supportflow-production-ai-reconcile.service
sudo systemctl status --no-pager supportflow-production-ai-reconcile.service
sudo journalctl -u supportflow-production-ai-reconcile.service -n 80 --no-pager
```

The service is a no-op when no Production AI pending journal exists. A
successful reconciliation reports one of `verify`, `already-restored`, or
`already-committed` (depending on the journal state). A failure leaves the
pending evidence in place and is visible in the systemd journal.

The service runs as root because it must use the Docker socket and write the
root-owned release journal. It is restricted to the Production AI state
directory, the shared release lock directory, and Docker's local API. It does
not need AWS credentials, SSM permissions, GitHub tokens, or secret values.
