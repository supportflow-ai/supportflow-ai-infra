#!/usr/bin/env python3
"""Download and verify an immutable GHCR digest artifact from a GitHub Actions CI run."""
import hashlib
import io
import ipaddress
import json
import os
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
import zipfile

AI_REPO = "supportflow-ai/ai-service"
DEFAULT_IMAGE = "ai-service"
ALLOWED_SOURCES = frozenset({
    ("supportflow-ai/ai-service", "ai-service"),
    ("supportflow-ai/ai-it-service-desk", "servicedesk-api"),
    ("supportflow-ai/ai-it-service-desk", "servicedesk-worker"),
    ("supportflow-ai/ai-it-service-desk", "servicedesk-database"),
})
ALLOWED_OUTPUT_KEYS = frozenset({"ai_image", "api_image", "worker_image", "database_image"})
TRUSTED_API_HOST = "api.github.com"
TRUSTED_HOST_SUFFIXES = (".blob.core.windows.net", ".githubusercontent.com")
REDIRECT_CODES = (301, 302, 303, 307, 308)
MAX_STORAGE_REDIRECTS = 3
MAX_PAGES = 10
MAX_ARCHIVE_BYTES = 1024 * 1024
MAX_MEMBER_BYTES = 64 * 1024
MAX_ARCHIVE_ENTRIES = 16
HOSTNAME_RE = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
SHA_RE = re.compile(r"[0-9a-f]{40}")
ARTIFACT_DIGEST_RE = re.compile(r"sha256:([0-9a-f]{64})")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse automatic redirects so credentials and signed URLs never leak cross-host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _parsed_https_443(url: str):
    if not isinstance(url, str) or not url:
        return None, None
    parsed = urllib.parse.urlparse(url)
    try:
        port = parsed.port
    except ValueError:
        return None, None
    if parsed.scheme != "https" or port not in (None, 443):
        return None, None
    if parsed.username or parsed.password:
        return None, None
    raw_host = parsed.hostname
    if not raw_host or raw_host.endswith(".") or ".." in raw_host:
        return None, None
    host = raw_host.lower()
    if not HOSTNAME_RE.fullmatch(host):
        return None, None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return parsed, host
    return None, None


def is_trusted_api_url(url: str) -> bool:
    parsed, host = _parsed_https_443(url)
    return parsed is not None and host == TRUSTED_API_HOST


def is_trusted_storage_url(url: str) -> bool:
    parsed, host = _parsed_https_443(url)
    if parsed is None:
        return False
    return any(host.endswith(suffix) and len(host) > len(suffix) for suffix in TRUSTED_HOST_SUFFIXES)


def _read_bounded(response, max_bytes: int) -> bytes:
    data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Artifact download exceeds maximum allowed size ({max_bytes} bytes)")
    return data


def _fetch_json_no_redirect(
    url: str,
    headers: dict[str, str],
    *,
    opener=None,
    validate_api_url: bool = True,
) -> dict:
    if validate_api_url and not is_trusted_api_url(url):
        raise ValueError("GitHub API request URL is not trusted HTTPS api.github.com:443")
    api_opener = opener or urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url, headers=headers)
    try:
        with api_opener.open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as response:
        code = response.code
        response.close()
        if code in REDIRECT_CODES:
            raise ValueError(
                f"GitHub API request returned redirect HTTP {code}; refusing to forward credentials"
            )
        raise


def _default_fetch_json(url: str, headers: dict[str, str]) -> dict:
    return _fetch_json_no_redirect(url, headers, validate_api_url=True)


def _validate_source(repository: str, image_name: str) -> None:
    if (repository, image_name) not in ALLOWED_SOURCES:
        raise ValueError(f"Unsupported GHCR digest artifact source: {repository} / {image_name}")


def _extract_redirect_location(response: urllib.error.HTTPError, context: str) -> str:
    location = response.headers.get("Location")
    response.close()
    if not location:
        raise ValueError(f"{context} redirect did not include a Location header")
    if not is_trusted_storage_url(location):
        raise ValueError(f"{context} returned an untrusted storage redirect")
    return location


def download_actions_artifact(
    url: str,
    headers: dict[str, str],
    *,
    api_opener=None,
    storage_opener=None,
    max_bytes: int = MAX_ARCHIVE_BYTES,
    max_redirects: int = MAX_STORAGE_REDIRECTS,
) -> bytes:
    if not is_trusted_api_url(url):
        raise ValueError("Artifact API URL is not trusted HTTPS api.github.com:443")

    opener = api_opener or urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(request, timeout=30) as response:
            return _read_bounded(response, max_bytes)
    except urllib.error.HTTPError as response:
        if response.code not in REDIRECT_CODES:
            response.close()
            raise
        current_url = _extract_redirect_location(response, "GitHub artifact download")

    # Signed URL carries its own short-lived authorization; never send GitHub headers
    # and never allow automatic redirects across hops.
    redirect_opener = storage_opener or urllib.request.build_opener(NoRedirect)
    for _ in range(max_redirects):
        if not is_trusted_storage_url(current_url):
            raise ValueError("Artifact storage hop URL is not trusted HTTPS port 443")
        hop_request = urllib.request.Request(current_url)
        try:
            with redirect_opener.open(hop_request, timeout=60) as response:
                final_url = response.geturl()
                if not is_trusted_storage_url(final_url):
                    raise ValueError("Artifact storage redirected to an untrusted host")
                return _read_bounded(response, max_bytes)
        except urllib.error.HTTPError as response:
            if response.code not in REDIRECT_CODES:
                response.close()
                raise
            current_url = _extract_redirect_location(response, "Artifact storage")

    raise ValueError(f"Artifact storage exceeded maximum redirect hops ({max_redirects})")


def find_digest_artifact(
    base_url: str,
    run_id: str,
    sha: str,
    headers: dict[str, str],
    *,
    image_name: str = DEFAULT_IMAGE,
    fetch_json=None,
) -> dict:
    if not is_trusted_api_url(base_url):
        raise ValueError("GitHub API base URL is not trusted HTTPS api.github.com:443")
    fetcher = fetch_json or _default_fetch_json
    expected_name = f"ghcr-{image_name}-{sha}"
    expected_run_id = int(run_id)
    matches = []
    seen_count = 0
    total_count = None
    last_page_len = 0
    exhausted = False

    for page in range(1, MAX_PAGES + 1):
        url = f"{base_url}/actions/runs/{run_id}/artifacts?per_page=100&page={page}"
        payload = fetcher(url, headers)
        items = payload.get("artifacts", [])
        if not isinstance(items, list):
            raise ValueError("Invalid artifacts response payload")
        last_page_len = len(items)
        if "total_count" in payload and payload["total_count"] is not None:
            if type(payload["total_count"]) is not int or payload["total_count"] < 0:
                raise ValueError("Invalid artifacts total_count payload")
            total_count = payload["total_count"]
        for item in items:
            if item.get("name") == expected_name and not item.get("expired"):
                workflow_run = item.get("workflow_run")
                if isinstance(workflow_run, dict) and workflow_run.get("id") not in (None, expected_run_id):
                    raise ValueError(
                        f"Artifact {expected_name} belongs to unexpected workflow run {workflow_run.get('id')}"
                    )
                matches.append(item)
        seen_count += last_page_len
        if total_count is not None:
            if seen_count >= total_count:
                exhausted = True
                break
            if last_page_len == 0:
                raise ValueError(
                    f"Artifacts pagination ended early ({seen_count}/{total_count}) for CI run {run_id}"
                )
        elif last_page_len < 100:
            exhausted = True
            break

    if not exhausted:
        raise ValueError(
            f"Artifacts pagination exceeded MAX_PAGES ({MAX_PAGES}) before verifying all artifacts "
            f"(seen={seen_count}, total_count={total_count}) in CI run {run_id}"
        )

    if len(matches) != 1:
        raise ValueError(
            f"Expected one unexpired {expected_name} artifact in CI run {run_id}; found {len(matches)}"
        )
    return matches[0]


def _is_safe_member(info: zipfile.ZipInfo) -> bool:
    name = info.filename
    if name.startswith("/") or name.startswith("\\") or ".." in name.replace("\\", "/").split("/"):
        return False
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        return False
    return True


def extract_verified_ghcr_image(
    archive_bytes: bytes,
    sha: str,
    *,
    expected_digest: str | None = None,
    repository: str = AI_REPO,
    image_name: str = DEFAULT_IMAGE,
) -> str:
    _validate_source(repository, image_name)
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError("Artifact archive exceeds maximum allowed size")
    if expected_digest is not None:
        digest_match = ARTIFACT_DIGEST_RE.fullmatch(expected_digest)
        if not digest_match:
            raise ValueError("GitHub artifact digest metadata is not a valid SHA-256 digest")
        actual_hash = hashlib.sha256(archive_bytes).hexdigest()
        if actual_hash != digest_match.group(1):
            raise ValueError("Downloaded digest artifact SHA-256 mismatch")

    expected_filename = f"{image_name}.json"
    image_digest_re = re.compile(rf"ghcr\.io/supportflow-ai/{re.escape(image_name)}@sha256:[0-9a-f]{{64}}")

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("CI digest artifact contains too many archive entries")
        json_entries = []
        for info in entries:
            if info.is_dir():
                continue
            if not _is_safe_member(info):
                raise ValueError("CI digest artifact contains an unsafe archive entry")
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError("CI digest artifact member exceeds maximum allowed size")
            normalized = info.filename.replace("\\", "/")
            if normalized == expected_filename or normalized.endswith("/" + expected_filename):
                json_entries.append(info)
        if len(json_entries) != 1:
            raise ValueError(f"CI digest artifact must contain exactly one {expected_filename}")
        with archive.open(json_entries[0]) as stream:
            raw = stream.read(MAX_MEMBER_BYTES + 1)
        if len(raw) > MAX_MEMBER_BYTES:
            raise ValueError("CI digest artifact member exceeds maximum allowed size")

    metadata = json.loads(raw)
    if not isinstance(metadata, dict):
        raise ValueError("CI digest metadata must be a JSON object")
    if metadata.get("repository") != repository or metadata.get("commit") != sha:
        raise ValueError("Digest artifact repository or source SHA mismatch")
    image = metadata.get("images", {}).get(image_name, "")
    if not isinstance(image, str) or not image_digest_re.fullmatch(image):
        raise ValueError("CI artifact does not contain an immutable GHCR digest")
    return image


def extract_verified_ai_image(
    archive_bytes: bytes,
    sha: str,
    *,
    expected_digest: str | None = None,
    repository: str = AI_REPO,
) -> str:
    return extract_verified_ghcr_image(
        archive_bytes,
        sha,
        expected_digest=expected_digest,
        repository=repository,
        image_name=DEFAULT_IMAGE,
    )


def resolve_ghcr_image_from_ci(
    sha: str,
    run_id: str,
    token: str,
    *,
    repository: str = AI_REPO,
    image_name: str = DEFAULT_IMAGE,
    fetch_json=None,
    api_opener=None,
    storage_opener=None,
) -> str:
    _validate_source(repository, image_name)
    if not SHA_RE.fullmatch(sha):
        raise ValueError("SOURCE_SHA must be a full 40-character hexadecimal SHA")
    if not str(run_id).isdigit() or int(run_id) <= 0:
        raise ValueError("CI_RUN_ID must be a positive integer")
    if not token:
        raise ValueError("SOURCE_REPO_READ_TOKEN with Actions read permission is required")

    base_url = f"https://api.github.com/repos/{repository}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    artifact = find_digest_artifact(
        base_url,
        str(run_id),
        sha,
        headers,
        image_name=image_name,
        fetch_json=fetch_json,
    )
    artifact_id = artifact.get("id")
    if not isinstance(artifact_id, int) or artifact_id <= 0:
        raise ValueError("CI digest artifact is missing a valid artifact ID")
    expected_digest = artifact.get("digest") or None
    archive_bytes = download_actions_artifact(
        f"{base_url}/actions/artifacts/{artifact_id}/zip",
        headers,
        api_opener=api_opener,
        storage_opener=storage_opener,
    )
    return extract_verified_ghcr_image(
        archive_bytes,
        sha,
        expected_digest=expected_digest,
        repository=repository,
        image_name=image_name,
    )


def resolve_ai_image_from_ci(
    sha: str,
    run_id: str,
    token: str,
    *,
    repository: str = AI_REPO,
    fetch_json=None,
    api_opener=None,
    storage_opener=None,
) -> str:
    return resolve_ghcr_image_from_ci(
        sha,
        run_id,
        token,
        repository=repository,
        image_name=DEFAULT_IMAGE,
        fetch_json=fetch_json,
        api_opener=api_opener,
        storage_opener=storage_opener,
    )


def main() -> None:
    repository = os.environ.get("IMAGE_REPO", AI_REPO)
    image_name = os.environ.get("IMAGE_NAME", DEFAULT_IMAGE)
    output_key = os.environ.get("OUTPUT_KEY", "ai_image")
    run_id = os.environ.get("CI_RUN_ID") or os.environ.get("AI_CI_RUN_ID", "")
    if output_key not in ALLOWED_OUTPUT_KEYS:
        raise SystemExit(f"Digest artifact verification failed: unsupported OUTPUT_KEY {output_key}")
    try:
        image = resolve_ghcr_image_from_ci(
            os.environ.get("SOURCE_SHA", ""),
            run_id,
            os.environ.get("SOURCE_REPO_READ_TOKEN", ""),
            repository=repository,
            image_name=image_name,
        )
    except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError, urllib.error.HTTPError) as error:
        raise SystemExit(f"Digest artifact verification failed: {error}") from None

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(f"{output_key}={image}\n")
    print(f"Verified {image_name} image digest from CI artifact: {image}")


if __name__ == "__main__":
    main()
