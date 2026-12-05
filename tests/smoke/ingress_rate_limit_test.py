"""Kiểm tra ngân sách ingress trên hai upstream bằng cấu hình NGINX của repo."""

import argparse
import base64
import http.client
import io
import json
import subprocess
import time
import uuid
from pathlib import Path


ERROR = "Bạn đã gửi quá nhiều yêu cầu trong thời gian ngắn. Vui lòng thử lại sau."


class ResponseStream:
    def __init__(self, data):
        self.data = data

    def makefile(self, *_args):
        return io.BytesIO(self.data)


class SmokeStack:
    def __init__(self, context):
        directory = Path(__file__).resolve().parent / "ingress-rate-limit"
        project = f"supportflow-t04-qa-{uuid.uuid4().hex[:10]}"
        self.base = [
            "docker", "--context", context, "compose", "-p", project,
            "-f", str(directory / "compose.yml"),
        ]
        self.limited = self.base + ["-f", str(directory / "compose.limits.yml")]
        self.observed = []

    def request(self, client, path, *, method="POST", attempt=1, backend_quota=False):
        body = b"{}" if method == "POST" else b""
        request = (
            f"{method} {path} HTTP/1.1\r\n"
            f"Host: gateway\r\nConnection: close\r\n"
            f"User-Agent: qa-nat-actor-{attempt}\r\n"
            f"X-Forwarded-For: 198.51.100.{attempt}\r\n"
            f"X-Real-IP: 192.0.2.{attempt}\r\n"
            f"Forwarded: for=192.0.2.{attempt}\r\n"
            f"X-QA-Backend-Quota: {'yes' if backend_quota else 'no'}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode("ascii") + body
        # Use Python's HTTPConnection so request framing and response reads
        # are handled by the standard library, not Docker exec stdin or BusyBox nc.
        http_client = (
            "import base64,http.client,sys\\n"
            "raw=base64.b64decode(sys.argv[1])\\n"
            "head,body=raw.split(b'\\\\r\\\\n\\\\r\\\\n',1)\\n"
            "lines=head.decode('iso-8859-1').split('\\\\r\\\\n')\\n"
            "method,path,_=lines[0].split(' ',2)\\n"
            "headers={}\\n"
            "for line in lines[1:]:\\n"
            " name,value=line.split(':',1)\\n"
            " headers[name]=value.strip()\\n"
            "conn=http.client.HTTPConnection('gateway',80,timeout=10)\\n"
            "conn.request(method,path,body=body,headers=headers)\\n"
            "response=conn.getresponse()\\n"
            "output=(f'HTTP/1.1 {response.status} {response.reason}\\\\r\\\\n').encode()\\n"
            "output+=b''.join(f'{k}: {v}\\\\r\\\\n'.encode() for k,v in response.getheaders())\\n"
            "output+=b'\\\\r\\\\n'+response.read()\\n"
            "sys.stdout.buffer.write(output)\\n"
            "conn.close()"
        )
        command = self.base + [
            "exec", "-T", client, "python", "-c", http_client,
            base64.b64encode(request).decode("ascii"),
        ]
        result = subprocess.run(
            command, capture_output=True, check=False, timeout=15,
        )
        if result.returncode != 0 or not result.stdout:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Python HTTP client không nhận được HTTP response "
                f"(exit={result.returncode}); stderr={stderr or '<empty>'}"
            )
        response = http.client.HTTPResponse(ResponseStream(result.stdout))
        response.begin()
        content = response.read()
        return response, content

    def wait_gateway(self):
        # Probe through the gateway container's loopback interface. Using the
        # client container here couples readiness to Docker DNS and nc behavior,
        # which are exercised separately by the actual smoke requests below.
        probe = self.base + [
            "exec", "-T", "gateway", "wget", "-q", "-O", "/dev/null",
            "http://127.0.0.1/health/live",
        ]
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                subprocess.run(probe, check=True, capture_output=True, timeout=5)
                return
            except (OSError, subprocess.SubprocessError):
                time.sleep(0.4)
        raise RuntimeError("Gateway không trả liveness HTTP 200 qua loopback trong thời gian smoke.")

    def observe(self, label, client, path, **kwargs):
        response, body = self.request(client, path, **kwargs)
        self.observed.append({
            "case": label, "client": client, "path": path, "status": response.status,
            "upstream": response.getheader("X-QA-Upstream"),
            "retryAfter": response.getheader("Retry-After"),
            "contentType": response.getheader("Content-Type"),
        })
        return response, body

    def start(self):
        subprocess.run(
            self.limited + ["up", "-d", "--no-build", "--pull", "never"],
            check=True, timeout=50,
        )
        subprocess.run(self.base + ["exec", "-T", "gateway", "nginx", "-t"], check=True, timeout=15)
        self.wait_gateway()

    def rollback(self):
        subprocess.run(
            self.base + ["up", "-d", "--no-deps", "--force-recreate", "--pull", "never", "gateway"],
            check=True, timeout=35,
        )
        subprocess.run(self.base + ["exec", "-T", "gateway", "nginx", "-t"], check=True, timeout=15)
        self.wait_gateway()

    def close(self):
        subprocess.run(self.base + ["down", "--timeout", "2"], check=True, timeout=35)


def require(condition, error):
    if not condition:
        raise AssertionError(error)


def expect_ingress_rejection(result):
    response, body = result
    require(response.status == 429, "Request vượt ngân sách ingress phải trả HTTP 429.")
    require(response.headers.get_all("Retry-After") == ["60"], "Retry-After ingress sai.")
    require(response.getheader("X-QA-Upstream") is None, "Request bị ingress chặn đã đến upstream.")
    require(response.getheader("X-Content-Type-Options") == "nosniff", "Mất header bảo mật trên 429.")
    require(response.getheader("Content-Type") == "application/json", "Media type 429 sai.")
    require(json.loads(body) == {"error": ERROR}, "JSON 429 ingress không khớp Backend.")


def verify_limits(stack):
    def expect_eventual_rejection(label, client, path, start_attempt):
        for attempt in range(start_attempt, start_attempt + 8):
            result = stack.observe(f"{label} (attempt {attempt})", client, path, attempt=attempt)
            response, _ = result
            if response.status == 429:
                expect_ingress_rejection(result)
                return
            require(response.status == 400 and response.getheader("X-QA-Upstream"),
                    f"{label}: response không phải Backend 400 hoặc ingress 429.")
        raise AssertionError(f"{label}: không đạt HTTP 429 trong burst thử nghiệm.")

    first, _ = stack.observe("auth trên API thứ nhất", "client-a", "/api/auth/login")
    second, _ = stack.observe("auth cùng IP trên API thứ hai", "client-a", "/api/AUTH/login", attempt=2)
    ingress_a = first.getheader("X-QA-Received-XFF")
    upstreams = {first.getheader("X-QA-Upstream"), second.getheader("X-QA-Upstream")}
    require(first.status == second.status == 400, "Hai request đầu phải đến Backend.")
    require(None not in upstreams and len(upstreams) == 2, "Cần quan sát hai upstream với cùng một IP.")
    require(ingress_a and second.getheader("X-QA-Received-XFF") == ingress_a, "XFF phải giữ IP thật.")
    require(ingress_a != "198.51.100.1", "Upstream đã nhận địa chỉ XFF do client gửi.")
    require(first.getheader("X-QA-Received-Forwarded") is None, "Forwarded từ client phải được bỏ.")

    expect_eventual_rejection("auth vượt ngân sách cùng IP NAT", "client-a",
                              "/api/auth/register", 3)
    expect_ingress_rejection(stack.observe("revoke cùng ngân sách auth", "client-a",
                                           "/api/auth/revoke", attempt=12))

    other, _ = stack.observe("IP khác còn đủ ngân sách", "client-b", "/api/auth/login")
    ingress_b = other.getheader("X-QA-Received-XFF")
    require(other.status == 400 and ingress_b and ingress_b != ingress_a, "Hai IP phải có quota riêng.")
    upstream_response, body = stack.observe(
        "giữ nguyên 429 upstream", "client-b", "/api/auth/login", attempt=2, backend_quota=True,
    )
    require(upstream_response.status == 429 and upstream_response.getheader("X-QA-Upstream"),
            "429 do Backend phải đi qua gateway.")
    require(upstream_response.headers.get_all("Retry-After") == ["37"]
            and json.loads(body) == {"error": "qa-backend-quota"}, "Gateway đã đổi phản hồi 429 của Backend.")
    expect_eventual_rejection("IP thứ hai vượt ngân sách riêng", "client-b",
                              "/api/auth/login", 3)

    refresh_upstream_seen = False
    for attempt in range(1, 9):
        result = stack.observe("refresh dùng ngân sách độc lập", "client-a",
                               "/api/auth/refresh", attempt=attempt)
        response, _ = result
        if response.status == 429:
            expect_ingress_rejection(result)
            break
        require(response.status == 400 and response.getheader("X-QA-Upstream"),
                "Refresh phải đi tới Backend trước khi vượt quota riêng.")
        refresh_upstream_seen = True
    else:
        raise AssertionError("Refresh không bị giới hạn sau khi vượt burst.")
    require(refresh_upstream_seen, "Auth quota không được làm cạn ngân sách refresh.")

    response, _ = stack.observe("refresh trên IP thứ hai", "client-b", "/api/auth/refresh")
    require(response.status == 400, "Refresh của IP thứ hai phải có ngân sách riêng.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Docker context local.")
    args = parser.parse_args()
    stack = SmokeStack(args.context)
    try:
        stack.start()
        verify_limits(stack)
        stack.rollback()
        for attempt in range(1, 5):
            response, _ = stack.observe("gỡ profile QA", "client-a", "/api/auth/login", attempt=attempt)
            require(response.status == 400, "Gỡ profile phải khôi phục proxy không có ingress quota.")
    except Exception:
        subprocess.run(stack.base + ["logs", "--no-color", "gateway"], check=False, timeout=15)
        raise
    finally:
        print(json.dumps(stack.observed, indent=2))
        stack.close()
    print("PASS T-04 ingress và rollback")


if __name__ == "__main__":
    main()
