"""Đối soát bản ghi cục bộ. Không cấp quyền SSM hay thay alias."""
import json
import os
import secrets
import time
from pathlib import Path

if __package__:
    from .release_bundle import require, sha
    from .release_gateway import atomic
else:
    from release_bundle import require, sha
    from release_gateway import atomic


def reconcile(record, owner, host, alias, now):
    require(record['owner']==owner and record['before']!=record['after'] and record['after'],
            'Không xác nhận được chủ lượt')
    if host=='running' and now < record['deadline']:
        return 'wait'
    if host=='committed':
        require(alias==record['after'],'Alias lệch sau commit')
        return 'verify'
    require(host=='restored','Chưa xác định được kết quả trên host')
    if alias==record['before']:
        return 'verify'
    require(alias==record['after'] and record.get('changed_by')==owner,'Có thay đổi ngoài lượt')
    return 'restore' if record['before'] else 'remove'


def deliver(job, proof, now=None):
    """Lệnh phụ chỉ ghi ACK một lần vào thư mục lượt đang chờ."""
    ready = json.loads((job/'ready.json').read_bytes())
    require(proof['ready']==ready and (time.time() if now is None else now)<ready['deadline'],
            'Sai lượt hoặc hết giờ')
    require(proof['smoke']=='success' and proof['ai']==ready['ai'],'Sai smoke hoặc AI')
    if ready['web']:
        require(proof['web']==ready['web'] and proof['web']['state']=='READY','Sai alias Web')
    temp = job/secrets.token_hex(16)
    with temp.open('x',encoding='utf8') as out:
        json.dump(dict(ready,result='success'),out)
        out.flush()
        os.fsync(out.fileno())
    try:
        os.link(temp,job/'ack.json')
    finally:
        temp.unlink()


def reconcile_host(root, owner, runtime, alias, compare_exchange, smoke, locks=Path('/var/lock')):
    """Đối soát dưới khóa. Adapter alias phải hỗ trợ đổi có điều kiện theo phiên bản."""
    import fcntl
    from contextlib import ExitStack

    repo, workflow, project, run_id, attempt = owner
    expected_workflows = {
        'staging': ('staging-release.yml','staging-backend-deploy.yml'),
        'production': ('production-deploy.yml','production-backend-deploy.yml'),
        'staging-ai-runtime': ('staging-ai-runtime-deploy.yml',),
        'production-ai-runtime': ('production-ai-runtime-deploy.yml',),
    }
    require(repo == 'supportflow-ai/supportflow-ai-infra'
            and project in expected_workflows
            and workflow in expected_workflows[project]
            and all(type(n) is int and n > 0 for n in (run_id,attempt)), 'Sai chủ lượt')
    state = root/project
    job = state/'runs'/sha(json.dumps(owner).encode())
    pending = state/'pending.json'
    current = state/'current.json'
    result = job/'result.json'
    with ExitStack() as guard:
        for name in ('supportflow-release','supportflow-'+project,'supportflow-reconcile-'+project):
            handle = guard.enter_context((locks/(name+'.lock')).open('a'))
            try:
                fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 'wait'
        if not pending.exists():
            done = json.loads(result.read_bytes())
            require(done['owner']==owner and done['phase'] in ('restored','committed'),'Chưa có kết quả')
            backend_workflow = workflow in ('staging-backend-deploy.yml','production-backend-deploy.yml')
            if project in ('staging-ai-runtime','production-ai-runtime'):
                pointer = json.loads(current.read_bytes()) if current.exists() else None
                require(done['phase'] != 'committed' or
                        (pointer is not None and pointer['owner']==owner and
                         pointer['sha256']==done['sha256'] and pointer['ai']==done['ai']),
                        'Sai AI runtime pointer sau commit')
                require(runtime(project,pointer) is True and smoke(project,pointer) is True,
                        'Không xác nhận được isolated AI Runtime')
            elif backend_workflow:
                pointer = json.loads(current.read_bytes()) if current.exists() else None
                require(done['phase'] != 'committed' or
                        (pointer is not None and pointer['owner']==owner and pointer['sha256']==done['sha256']),
                        'Sai Backend pointer sau commit')
                require(runtime(project,pointer) is True, 'Backend runtime không khớp trạng thái giao dịch')
            elif done['phase']=='committed':
                pointer = json.loads(current.read_bytes())
                require(pointer['owner']==owner and pointer['sha256']==done['sha256']
                        and pointer['web']==done['after'] and runtime(project,pointer) is True
                        and alias(project)['web']==done['after'] and smoke(project,done['after']) is True,
                        'Không xác nhận được bản đã commit')
            return 'already-'+done['phase']
        raw = pending.read_bytes()
        record = json.loads(raw)
        require(record['owner']==owner,'Sai chủ lượt')
        pointer = json.loads(current.read_bytes()) if current.exists() else None
        if project in ('staging-ai-runtime','production-ai-runtime'):
            if pointer and all(pointer.get(k)==record[k] for k in ('id','sha256','config_sha256','owner','ai')):
                status = 'committed'
            else:
                require(record['phase']=='restored' and pointer==record['baseline'],
                        'Cần đối soát AI Runtime trên host')
                status = 'restored'
            require(runtime(project,pointer) is True and smoke(project,pointer) is True,
                    'AI Runtime không khớp trạng thái giao dịch')
            require(pending.read_bytes()==raw,'Pending state changed during reconciliation')
            record.update(phase=status,action='verify')
            atomic(result,json.dumps(record).encode())
            pending.unlink()
            return 'verify'
        if workflow in ('staging-backend-deploy.yml','production-backend-deploy.yml'):
            if pointer and all(pointer.get(k)==record[k] for k in ('id','sha256','config_sha256','owner')):
                status = 'committed'
            else:
                require(record['phase']=='restored' and pointer==record['baseline'],
                        'Cần đối soát Backend trên host')
                status = 'restored'
            require(runtime(project,pointer) is True, 'Backend runtime không khớp trạng thái giao dịch')
            require(pending.read_bytes()==raw,'Pending state changed during Backend reconciliation')
            record.update(phase=status,action='verify')
            atomic(result,json.dumps(record).encode())
            pending.unlink()
            return 'verify'
        if pointer and all(pointer.get(k)==record[k] for k in ('id','sha256','config_sha256','owner')):
            require(pointer['web']==record['after'],'Sai Web đã commit')
            status = 'committed'
        else:
            require(record['phase']=='restored' and pointer==record['baseline'],'Cần đối soát host thủ công')
            status = 'restored'
        require(runtime(project,pointer) is True,'Runtime không khớp')
        observed = alias(project)
        record['changed_by'] = observed['owner']
        if record['before']==record['after']:
            require(observed['web']==record['before'],'Alias ngoài lượt')
            action = 'verify'
        else:
            action = reconcile(record,owner,status,observed['web'],time.time())
        expected = record['after'] if status=='committed' else record['before']
        if action in ('restore','remove'):
            require(pending.read_bytes()==raw and alias(project)==observed,'Đã có thay đổi ngoài lượt')
            require(compare_exchange(project,observed,expected) is True,'Không thể khôi phục alias')
        require(alias(project)['web']==expected and smoke(project,expected) is True
                and runtime(project,pointer) is True and alias(project)['web']==expected
                and pending.read_bytes()==raw,'Chưa xác minh được phục hồi')
        record.update(phase=status,action=action)
        atomic(result,json.dumps(record).encode())
        pending.unlink()
        return action
