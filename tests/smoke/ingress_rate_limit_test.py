"""Kiểm tra ngân sách ingress trên hai upstream bằng cấu hình NGINX của repo."""

import argparse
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
        result = subprocess.run(
            self.base + ["exec", "-T", client, "nc", "-w", "4", "gateway", "80"],
            input=request, capture_output=True, check=True, timeout=10,
        )
        response = http.client.HTTPResponse(ResponseStream(result.stdout))
        response.begin()
        content = response.read()
        return response, content

    def wait_gateway(self):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                response, _ = self.request("client-a", "/health/live", method="GET")
                if response.status == 200:
                    return
            except (OSError, http.client.HTTPException, subprocess.SubprocessError):
                pass
            time.sleep(0.4)
        raise RuntimeError("Gateway không trả liveness HTTP 200 trong thời gian smoke.")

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
    first, _ = stack.observe("auth trên API thứ nhất", "client-a", "/api/auth/login")
    second, _ = stack.observe("auth cùng IP trên API thứ hai", "client-a", "/api/AUTH/login", attempt=2)
    ingress_a = first.getheader("X-QA-Received-XFF")
    upstreams = {first.getheader("X-QA-Upstream"), second.getheader("X-QA-Upstream")}
    require(first.status == second.status == 400, "Hai request trong burst phải đến Backend.")
    require(None not in upstreams and len(upstreams) == 2, "Cần quan sát hai upstream với cùng một IP.")
    require(ingress_a and second.getheader("X-QA-Received-XFF") == ingress_a, "XFF phải giữ IP thật.")
    require(ingress_a != "198.51.100.1", "Upstream đã nhận địa chỉ XFF do client gửi.")
    require(first.getheader("X-QA-Received-Forwarded") is None, "Forwarded từ client phải được bỏ.")

    third, _ = stack.observe("auth cuối trong burst, cùng IP NAT", "client-a",
                              "/api/auth/register", attempt=3)
    require(third.status == 400 and third.getheader("X-QA-Upstream"),
            "Auth burst cho phép hai request vượt rate, không được chặn request thứ ba.")
    expect_ingress_rejection(stack.observe("revoke vượt burst, cùng IP NAT", "client-a",
                                           "/api/auth/revoke", attempt=4))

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
    expect_ingress_rejection(stack.observe("IP thứ hai vượt ngân sách riêng", "client-b",
                                           "/api/auth/login", attempt=3))

    for attempt in range(1, 4):
        response, _ = stack.observe("refresh còn ngân sách", "client-a",
                                    "/api/auth/refresh", attempt=attempt)
        require(response.status == 400, "Refresh phải dùng burst riêng dù auth đã bị chặn.")
    expect_ingress_rejection(stack.observe("refresh vượt burst", "client-a",
                                           "/api/auth/refresh", attempt=4))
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
