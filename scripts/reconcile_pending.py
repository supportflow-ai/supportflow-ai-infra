"""Entrypoint máy thử. Adapter vận hành được cài ngoài Git và không đọc từ artifact."""
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from .release_decision import reconcile_host
else:
    from release_decision import reconcile_host

ROOT=Path('/opt/supportflow-ai-infra/.deploy-state')
ADAPTER='/opt/supportflow-test/bin/preview-control'


def controller(action,project,*values):
    output=subprocess.run([ADAPTER,'--isolated-only',action,project],
                          input=json.dumps(values).encode(),capture_output=True,
                          timeout=30,check=True).stdout
    return json.loads(output)


def scan(root,invoke,locks=Path('/var/lock')):
    if not root.is_dir():
        raise ValueError('Thiếu thư mục trạng thái máy thử')
    for target in ('staging','production'):
        pending=root/target/'pending.json'
        if not pending.is_file():
            continue
        owner=json.loads(pending.read_bytes())['owner']
        if owner[2]!=target:
            raise ValueError('Sai đích')
        action=reconcile_host(root,owner,
            lambda project,pointer:invoke('verify-host',project,pointer),
            lambda project:invoke('read-alias',project),
            lambda project,old,new:invoke('compare-exchange',project,old,new),
            lambda project,expected:invoke('smoke',project,expected),locks)
        print(target,action)


if __name__=='__main__':
    if sys.argv[1:]!=['--isolated-only'] or not Path('/etc/supportflow/isolated-test').is_file():
        raise SystemExit('Chỉ chạy trên máy thử đã xác minh')
    scan(ROOT,controller)
