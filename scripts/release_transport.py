"""Vận chuyển gói P0. Bootstrap và release_bundle.py phải cài riêng, chỉ đọc."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from . import release_bundle as b
else:
    import release_bundle as b


def location(project, commit, digest):
    b.require(project in b.PROJECTS and re.fullmatch('[a-f0-9]{40}',commit)
              and re.fullmatch('[a-f0-9]{64}',digest),'Sai khóa gói')
    return f'releases/{project}/{commit}/{digest}.tar.gz'


def _aws(args):
    try:
        return subprocess.run(args, timeout=120, check=True,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except subprocess.CalledProcessError as exc:
        # Surface AWS service diagnostics in Actions logs; never print credentials.
        if exc.stderr:
            print(exc.stderr.rstrip(), file=sys.stderr)
        raise


def transfer(action, project, commit, digest, file):
    key = location(project,commit,digest)
    args = ['aws','s3api',action,'--bucket',os.environ['RELEASE_BUCKET'],
            '--expected-bucket-owner',os.environ['RELEASE_ACCOUNT_ID'],'--key',key]
    if action == 'put-object':
        meta = b.verify(file.read_bytes(),digest,project)
        b.require(meta['infra_sha']==commit,'Sai nguồn Infra')
        args.extend(['--if-none-match','*','--body',str(file)])
        try:
            _aws(args)
            return
        except subprocess.CalledProcessError as exc:
            # S3 conditional create is immutable. A 412 means the key already
            # exists; accept it only after downloading and verifying its bytes.
            error = (exc.stderr or '') + ' ' + str(exc.output or '')
            if 'PreconditionFailed' not in error and '412' not in error:
                raise
        with tempfile.TemporaryDirectory(prefix='release-existing-') as tmp:
            existing = Path(tmp) / 'existing.tar.gz'
            download = ['aws','s3api','get-object','--bucket',os.environ['RELEASE_BUCKET'],
                        '--expected-bucket-owner',os.environ['RELEASE_ACCOUNT_ID'],
                        '--key',key,str(existing)]
            _aws(download)
            existing_meta = b.verify(existing.read_bytes(),digest,project)
            b.require(existing_meta['infra_sha']==commit,'Bundle S3 hiện hữu sai nguồn Infra')
        return
    b.require(action=='get-object' and not file.exists(),'Không ghi đè gói')
    args.append(str(file))
    _aws(args)
    meta = b.verify(file.read_bytes(),digest,project)
    b.require(meta['infra_sha']==commit,'Sai nguồn Infra')


def prepare(approval, work):
    target = approval['project']
    path = work/'payload.tar.gz'
    transfer('get-object',target,approval['infra_sha'],approval['sha256'],path)
    b.verify(path.read_bytes(),approval['sha256'],target,work/'verified')
    return work/'verified/scripts/release_host.py', path


if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1]=='publish':
        project,commit,digest,path = sys.argv[2:]
        transfer('put-object',project,commit,digest,Path(path))
    elif sys.argv[1]=='verify-download':
        with tempfile.TemporaryDirectory() as tmp:
            prepare(json.loads(Path(sys.argv[2]).read_bytes()),Path(tmp))
    else:
        raise SystemExit('publish hoặc verify-download')
