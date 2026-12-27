"""Verify source runs and immutable ZIP bytes before approval. No deployment rights."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

if __package__:
    from . import release_bundle
else:
    import release_bundle

WEB = "supportflow-ai/ai-it-service-desk-web"
TARGETS = ("staging", "production")
KEYS = {"ai-it-service-desk": "backend", "ai-it-service-desk-web": "web", "ai-service": "aiService"}
IMAGES = {"servicedesk-api", "servicedesk-worker", "servicedesk-database", "servicedesk-web", "ai-service"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def api(repo, path, raw=False):
    if repo == WEB:
        token = os.environ.get("SOURCE_REPO_ACTIONS_READ_TOKEN", "")
        require(bool(token), "SOURCE_REPO_ACTIONS_READ_TOKEN is required for Web Actions artifact download")
    else:
        token = os.environ["GH_TOKEN"]
    data = subprocess.check_output(["gh", "api", f"repos/{repo}/actions/{path}"],
                                   env={"GH_TOKEN": token, "PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})
    return data if raw else json.loads(data)


def check_run(pin, repo, workflow):
    require(pin["repo"] == repo and pin["ref"] == "refs/heads/staging", "repository/ref")
    require(re.fullmatch("[0-9a-f]{40}", pin["sha"]), "SHA")
    for field in ("run_id", "attempt"):
        require(type(pin[field]) is int and pin[field] > 0, field)
    run = api(repo, f"runs/{pin['run_id']}")
    require(run["repository"]["full_name"] == run["head_repository"]["full_name"] == repo
            and run["path"] == ".github/workflows/" + workflow
            and run["event"] in (("push",) if repo == WEB else ("push", "workflow_dispatch"))
            and run["head_branch"] == "staging" and run["head_sha"] == pin["sha"]
            and run["run_attempt"] == pin["attempt"] and run["id"] == pin["run_id"]
            and run["status"] == "completed" and run["conclusion"] == "success", "run mismatch")


def fetch(pin, key, name):
    ref = pin[key]
    require(type(ref["id"]) is int and ref["id"] > 0, "artifact ID")
    path = f"artifacts/{ref['id']}"
    meta = api(pin["repo"], path)
    require(meta["name"] == name and not meta["expired"] and meta["workflow_run"]["id"] == pin["run_id"]
            and meta["digest"] == "sha256:" + ref["hash"], "artifact metadata")
    data = api(pin["repo"], path + "/zip", True)
    require(digest(data) == ref["hash"], "artifact hash")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {}
        for item in archive.infolist():
            name = item.filename
            if item.is_dir():
                continue
            require(all(part not in ("", ".", "..") for part in name.split("/"))
                    and chr(92) not in name and ":" not in name and name not in files, "unsafe ZIP")
            files[name] = archive.read(item)
        return files


def verify_web(pin, save=False):
    check_run(pin, WEB, "ci.yml")
    origins = set()
    for target in TARGETS:
        files = fetch(pin, target, f"web-{target}-{pin['run_id']}-{pin['attempt']}")
        provenance = json.loads(files["provenance.json"])
        for field in ("repo", "run_id", "attempt", "ref", "sha"):
            require(provenance[field] == pin[field], field)
        require(provenance["target"] == target and provenance["manifest_sha256"] == digest(files["manifest.json"]),
                "Web target/manifest")
        require({"output/config.json", "output/static/index.html"} <= files.keys(), "prebuilt output")
        hashes = {k: digest(v) for k, v in files.items() if k not in ("manifest.json", "provenance.json")}
        require(hashes == json.loads(files["manifest.json"]), "Web bytes")
        api_url = "https://api" + ("-staging" if target=="staging" else "") + ".vonguyenanhkiet.id.vn/api"
        base = provenance["base"]
        prefix = f"/{pin['sha']}-{pin['run_id']}-{pin['attempt']}/"
        origin = base.removesuffix(prefix)
        require(base.endswith(prefix) and re.fullmatch(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,}",origin)
                and origin not in origins and provenance["api"]==api_url, "Web origin")
        origins.add(origin)
        require(base.encode() in files["output/static/index.html"] and
                any(api_url.encode() in v for k,v in files.items() if k.endswith(".js")), "Web URLs")
        if save:
            root = Path("web-" + target)
            root.mkdir()
            for k, v in files.items():
                path = root / k
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(v)


def manifest(release, lock, contract, rid):
    require(release["releaseId"] == rid and set(lock["digests"]) == IMAGES, "release")
    require(release["sources"] == {repo: lock[key] for repo, key in KEYS.items()}, "sources")
    require(all(re.fullmatch("[a-f0-9]{40}", sha) for sha in release["sources"].values()), "source SHA")
    require(all(re.fullmatch("sha256:[a-f0-9]{64}", d) for d in lock["digests"].values()), "digest")
    require(release["images"] == {k: "ghcr.io/supportflow-ai/" + k + "@" + d
                                  for k, d in lock["digests"].items()}, "images")
    require(contract["sha256"] == release["aiContractSha256"] and re.fullmatch("[0-9a-f]{64}", contract["sha256"])
            and contract["sourceRepository"] == "supportflow-ai/ai-it-service-desk"
            and contract["path"] == "contracts/ai/v1/openapi.yaml", "AI contract")


def s3_object(key, version=None):
    import tempfile
    bucket = os.environ["RELEASE_BUCKET"]
    owner = os.environ["RELEASE_ACCOUNT_ID"]
    require(re.fullmatch("[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
            and re.fullmatch("[0-9]{12}", owner), "S3 configuration")
    cmd = ["aws", "s3api", "get-object", "--bucket", bucket, "--expected-bucket-owner", owner,
           "--key", key, "--output", "json", "--no-cli-pager"]
    if version is not None:
        require(isinstance(version, str) and version and version != "null", "S3 version")
        cmd.extend(["--version-id", version])
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "data.json")
        meta = json.loads(subprocess.check_output([*cmd, str(path)]))
        actual = meta.get("VersionId")
        require(actual and actual != "null" and (version is None or actual == version), "S3 version")
        return actual, path.read_bytes()


def current_receipt(repo, expected=None):
    version, data = s3_object("releases/staging/current.json")
    pointer = json.loads(data)
    ref = pointer["receipt"]
    require(pointer["project"] == "staging" and pointer["state"] == "committed"
            and re.fullmatch("[a-f0-9]{64}", ref["hash"]), "staging pointer")
    anchor = dict(pointer_version=version, receipt_version=ref["version"], hash=ref["hash"])
    require(expected is None or expected == anchor, "staging changed")
    _, blob = s3_object("releases/staging/receipts/" + ref["hash"] + ".json", ref["version"])
    require(digest(blob) == ref["hash"], "receipt hash")
    receipt = json.loads(blob)
    source, web = receipt["source"], receipt["web"]
    require(receipt["project"] == "staging" and receipt["state"] == "committed"
            and receipt["level"] == "candidate" and receipt["conclusion"] == "success"
            and source["repo"] == repo and source["ref"] == "refs/heads/staging"
            and source["release_id"] == pointer["release_id"] == f"stg-{source['run_id']}-{source['attempt']}"
            and re.fullmatch("[a-f0-9]{40}", source["sha"])
            and receipt["runtime"]["web_sha"] == web["sha"]
            and receipt["runtime"]["deployment_id"] and receipt["logs"], "staging receipt")
    for field in ("artifact", "smoke"):
        require(type(source[field]["id"]) is int and source[field]["id"] > 0
                and re.fullmatch("[a-f0-9]{64}", source[field]["hash"]), field)
    return receipt, anchor


def verify_receipt(pin, web, images, runtime):
    require(isinstance(pin["staging"], dict), "missing receipt pin")
    receipt, _ = current_receipt(pin["repo"], pin["staging"])
    expected = {key: pin[key] for key in ("repo", "ref", "sha", "run_id", "attempt", "release_id",
                                          "artifact", "smoke", "bundles")}
    approved = pin["staging_deployment_id"]
    require(isinstance(approved, str) and approved and receipt["source"] == expected
            and receipt["web"] == web and receipt["runtime"]["deployment_id"] == approved
            and all(receipt["runtime"][k] == runtime[k] for k in
                    ("images","web_sha","artifact","gateway","schema","classifier","embedding","ai_enabled"))
            and runtime["images"] == images, "staging binding")


def verify_comment_replay(replay):
    """Cùng người, ticket, nội dung và khóa qua B → A → B phải chỉ ghi một lần."""
    require(isinstance(replay, dict), "missing comment replay")
    comment = replay.get("receipt_comment_id")
    trace = replay.get("trace")
    require(isinstance(comment, str) and re.fullmatch(
                r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", comment)
            and comment != "00000000-0000-0000-0000-000000000000"
            and replay.get("ids") == [comment] * 3
            and all(type(replay.get(k)) is int and replay[k] == 1
                    for k in ("comment_count", "receipt_count"))
            and isinstance(trace, str) and trace.strip(), "invalid comment replay")


def verify_matrix(evidence, pin, release, web):
    require(evidence["baseline"] == pin["baseline"], "baseline drift")
    buckets = set()
    for target in TARGETS:
        actual = evidence["runtime"][target]
        baseline = pin["baseline"][target]
        require(actual["images"] == release["images"] and actual["web_sha"] == web["sha"]
                and actual["deployment_id"] and actual["artifact"] == web[target], "runtime")
        require(actual["classifier"] == "rule" and actual["embedding"] == "local-e5"
                and type(actual["ai_enabled"]) is bool and actual["r2_live"] is True
                and actual["scanner_pong"] is True and actual["eicar_blocked"] is True,
                "AI/R2/scanner")
        require(actual["bucket_id_hash"] and re.fullmatch("[a-f0-9]{64}", actual["bucket_id_hash"]),
                "bucket")
        buckets.add(actual["bucket_id_hash"])
        # Kiểm bằng chứng HTTP từ đúng backend tới AI A và B, không lưu bearer.
        for version, digest in (("B", release["images"]["ai-service"]),
                                ("A", baseline["images"]["ai-service"] if baseline else None)):
            if digest is None:
                continue
            probe = actual["ai_probes"][version]
            require(probe["digest"] == digest and probe["trace"] and
                    probe["wrong"] == 401 and probe["missing"] == 401, "AI auth probe")
            if version == "B" or actual["ai_enabled"] or baseline["ai_enabled"]:
                require(probe["authorized"] == 200, "AI unavailable on rollback")
            else:
                require(probe["authorized"] in (200,401), "unknown AI baseline")
        require(actual["gateway"] == pin["gateway"] and actual["schema"] == release["migration"],
                "schema/gateway")
        require(actual["decisions"] == {"Accept":"success","Reject":"success","Override":"success"},
                "UI decisions")
        if baseline is None:
            require(actual["empty_target_verified"] is True, "first install")
            pairs = {"BB"}
        else:
            require(baseline["web_sha"] and baseline["deployment_id"] and baseline["images"]
                    and baseline["schema"] and baseline["gateway"] and baseline["sha256"], "baseline")
            pairs = {"AA","AB","BA","BB","mixed"}
            verify_comment_replay(actual.get("comment_replay"))
        for pair in pairs:
            row = actual["matrix"][pair]
            require(row["trace"] and row["login"] is True and row["refresh_cross_replica"] is True
                    and row["ticket_created"] is True and row["revision_updated"] is True
                    and row["stale_revision_status"] == 409 and row["audit_count"] == 1
                    and row["gateway_errors"] == 0, "matrix " + pair)
        for direction in ("AB","BA"):
            assets = actual["lazy"][direction]
            require(assets["unloaded"] is True and assets["draft_preserved"] is True
                    and assets["js_verified"] is True and assets["trace"], "lazy " + direction)
    require(len(buckets)==2, "shared bucket")


def candidate(pin, production):
    repo = os.environ["GITHUB_REPOSITORY"]
    check_run(pin, repo, "staging-release.yml")
    rid = pin["release_id"]
    require(rid == f"stg-{pin['run_id']}-{pin['attempt']}", "release attempt")
    runs = api(repo, f"workflows/ci.yml/runs?branch=staging&event=push&head_sha={pin['sha']}")
    require(runs["workflow_runs"] and runs["workflow_runs"][0]["conclusion"] == "success", "source CI")
    files = fetch(pin, "artifact", "staging-release-" + rid)
    release, lock, contract, web = [json.loads(files[k + ".json"])
                                    for k in ("release", "sources.lock", "contract.lock", "web-source")]
    manifest(release, lock, contract, rid)
    require(lock["web"] == web["sha"], "Web source")
    verify_web(web)
    for project in ("staging", "production", "ai-runtime"):
        meta = release_bundle.verify(files[project + ".tar.gz"], pin["bundles"][project], project)
        require(meta["infra_sha"] == pin["sha"]
                and meta["hashes"]["release.json"] == digest(json.dumps(release, sort_keys=True).encode()),
                "Infra source/manifest")
    evidence = json.loads(fetch(pin, "smoke", "smoke-" + rid)["smoke.json"])
    for key in ("repo", "sha", "run_id", "attempt", "release_id", "artifact", "bundles"):
        require(evidence[key] == pin[key], key)
    require(evidence["level"] == "candidate" and evidence["conclusion"] == "success"
            and evidence["lock"] == lock and evidence["web"] == web and evidence["logs"], "candidate smoke")
    verify_matrix(evidence, pin, release, web)
    for image in release["images"].values():
        subprocess.run(["docker", "buildx", "imagetools", "inspect", image], check=True, stdout=subprocess.DEVNULL)
    if production:
        require(json.loads(Path("sources.lock.json").read_bytes()) == lock, "production lock")
        require(json.loads(Path("releases", rid, "release.json").read_bytes()) == release, "production manifest")
        verify_receipt(pin, web, release["images"], evidence["runtime"]["staging"])
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(f"Candidate {rid} / {pin['sha']} / artifact {pin['artifact']['id']} / {pin['artifact']['hash']}", file=out)
        print(release["images"]["ai-service"], file=out)


if __name__ == "__main__":
    if sys.argv[1] == "web":
        if os.environ.get("WEB_SOURCE"):
            pin = json.loads(os.environ["WEB_SOURCE"])
        else:
            receipt, anchor = current_receipt(os.environ["GITHUB_REPOSITORY"])
            pin = receipt["web"]
            Path("staging-anchor.json").write_text(json.dumps(anchor))
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                print("Staging receipt SHA-256: " + anchor["hash"], file=summary)
        verify_web(pin, True)
        Path("web-source.json").write_text(json.dumps(pin))
    else:
        candidate(json.loads(os.environ["CANDIDATE"]), sys.argv[1] == "production")
