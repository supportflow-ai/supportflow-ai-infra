#!/usr/bin/env python3
"""Redact sensitive values from AI runtime deploy logs before SSM reporting."""
import ipaddress
import re

MAX_DIAGNOSTIC_LINES = 40
MAX_DIAGNOSTIC_CHARS = 1200

_ANSI_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ANSI_ESC_RE = re.compile(r"\x1b[@-Z\\-_]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b((?:proxy-)?authorization|set-cookie|cookie)\s*:\s*[^\r\n]+"
)
_SCHEME_AUTH_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_URL_QUERY_RE = re.compile(r"(https?://[^\s'\"<>?#]+)\?[^\s'\"<>#]+")
_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(?:"
    r"token|secret|pass(?:word|wd)?|pwd|credential|cookie|session|"
    r"dsn|conn(?:ection)?(?:[-_]?string)?|database[-_]?url|signature|auth|"
    r"api[-_]?key|access[-_]?key|private[-_]?key|signing[-_]?key|secret[-_]?key|"
    r"encryption[-_]?key|client[-_]?secret|private[-_]?token|"
    r"x[-_][a-z0-9_-]*(?:token|key|secret|auth|sig|signature|pass|pwd)"
    r")"
)
_ASSIGNMENT_KEY_RE = re.compile(r'("?)([A-Za-z][A-Za-z0-9_.-]*)\1(\s*[=:]\s*)')
_SAFE_STAGE_LINE_RE = re.compile(
    r"^(?:"
    r"status=\d+(?:\s+line=\d+)?\s+stage=[A-Za-z0-9_.-]+"
    r"|ROLLBACK (?:SUCCEEDED|FAILED)"
    r")$",
    re.IGNORECASE,
)
_AWS_ACCESS_KEY_RE = re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b")
_GH_TOKEN_RE = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_PRIVATE_OR_LINK_LOCAL_IPV4_RE = re.compile(
    r"\b(?:"
    r"10(?:\.\d{1,3}){3}|"
    r"172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|"
    r"192\.168(?:\.\d{1,3}){2}|"
    r"169\.254(?:\.\d{1,3}){2}"
    r")\b"
)
_IPV6_CANDIDATE_RE = re.compile(
    r"(?<![A-Za-z0-9])([0-9A-Fa-f:]*:[0-9A-Fa-f:.]+(?:%[A-Za-z0-9_.-]+)?|::)(?![A-Za-z0-9])"
)


def _strip_controls(line: str) -> str:
    text = _ANSI_OSC_RE.sub("", line)
    text = _ANSI_CSI_RE.sub("", text)
    text = _ANSI_ESC_RE.sub("", text)
    return _CTRL_RE.sub("", text).rstrip()


def _redact_uri_credentials(text: str) -> str:
    out = []
    pos = 0
    while True:
        idx = text.find("://", pos)
        if idx == -1:
            out.append(text[pos:])
            break
        start = idx + 3
        end = len(text)
        for ch_idx in range(start, len(text)):
            if text[ch_idx] in "/?# \t\r\n'\"<>":
                end = ch_idx
                break
        authority = text[start:end]
        at_idx = authority.rfind("@")
        if at_idx != -1:
            out.append(text[pos:start])
            out.append("[REDACTED]@")
            out.append(authority[at_idx + 1:])
            pos = end
        else:
            out.append(text[pos:start])
            pos = start
    return "".join(out)


def _redact_ipv6(text: str) -> str:
    def replace(match):
        raw = match.group(1)
        if raw.count(":") < 2 and raw != "::":
            return raw
        addr_part = raw.split("%", 1)[0]
        try:
            ipaddress.IPv6Address(addr_part)
        except ValueError:
            return raw
        return "[REDACTED_IP]"

    return _IPV6_CANDIDATE_RE.sub(replace, text)


def _consume_quoted_end(text: str, start: int, quote: str) -> tuple[int, bool]:
    idx = start + 1
    escaped = False
    while idx < len(text):
        ch = text[idx]
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == quote:
            return idx + 1, True
        idx += 1
    return len(text), False


def _redact_assignments(line: str, state: dict) -> str:
    out = []
    pos = 0
    saw_sensitive = False
    while pos < len(line):
        match = _ASSIGNMENT_KEY_RE.search(line, pos)
        if not match:
            out.append(line[pos:])
            break
        key = match.group(2)
        delim = match.group(3)
        if not _SENSITIVE_KEY_RE.search(key):
            out.append(line[pos:match.end()])
            pos = match.end()
            continue
        # Do not treat URL schemes such as https:// as sensitive keys.
        if ":" in delim and line[match.end():match.end() + 2] == "//":
            out.append(line[pos:match.end()])
            pos = match.end()
            continue
        # Ensure we are at a key boundary (not a substring inside a longer word).
        if match.start() > 0 and (line[match.start() - 1].isalnum() or line[match.start() - 1] in "_-"):
            out.append(line[pos:match.end()])
            pos = match.end()
            continue

        saw_sensitive = True
        out.append(line[pos:match.end()])
        val_start = match.end()
        if val_start >= len(line):
            out.append("[REDACTED]")
            pos = len(line)
            break

        quote = match.group(1)
        if quote == '"' and line[val_start:val_start + 1] == '"':
            end, closed = _consume_quoted_end(line, val_start, '"')
            out.append('"[REDACTED]"')
            if not closed:
                state["in_quote"] = '"'
                pos = len(line)
                break
            pos = end
        elif line[val_start] in ('"', "'"):
            qchar = line[val_start]
            end, closed = _consume_quoted_end(line, val_start, qchar)
            out.append("[REDACTED]")
            if not closed:
                state["in_quote"] = qchar
                pos = len(line)
                break
            pos = end
        elif ":" in delim:
            # Header-style "Key: value" may contain spaces; redact through end of line.
            out.append("[REDACTED]")
            pos = len(line)
            break
        else:
            end = val_start
            while end < len(line) and line[end] not in " \t,;":
                end += 1
            out.append("[REDACTED]")
            pos = end

    if saw_sensitive and state["in_quote"] is None:
        state["redact_continuation"] = True
    return "".join(out)


def _redact_line(line: str, state: dict) -> str:
    text = _strip_controls(line)
    if state["in_quote"] is not None:
        _, closed = _consume_quoted_end("\0" + text, 0, state["in_quote"])
        if closed:
            state["in_quote"] = None
        return "[REDACTED]"

    if state["redact_continuation"]:
        stripped = text.strip()
        if not stripped:
            return ""
        if _SAFE_STAGE_LINE_RE.match(stripped):
            state["redact_continuation"] = False
        else:
            return "[REDACTED]"

    if not text.strip():
        return ""

    text = _AUTH_HEADER_RE.sub(r"\1: [REDACTED]", text)
    text = _SCHEME_AUTH_RE.sub(r"\1 [REDACTED]", text)
    text = _URL_QUERY_RE.sub(r"\1?[REDACTED]", text)
    text = _redact_uri_credentials(text)
    text = _redact_assignments(text, state)
    text = _AWS_ACCESS_KEY_RE.sub("[REDACTED]", text)
    text = _GH_TOKEN_RE.sub("[REDACTED]", text)
    text = _JWT_RE.sub("[REDACTED]", text)
    text = _PRIVATE_OR_LINK_LOCAL_IPV4_RE.sub("[REDACTED_IP]", text)
    text = _redact_ipv6(text)
    return text


def redact_deploy_log(
    text: str,
    max_lines: int = MAX_DIAGNOSTIC_LINES,
    max_chars: int = MAX_DIAGNOSTIC_CHARS,
) -> str:
    if max_lines <= 0 or max_chars <= 0:
        return ""
    state = {"in_quote": None, "redact_continuation": False}
    cleaned_lines = []
    for raw_line in text.splitlines():
        redacted = _redact_line(raw_line, state)
        if redacted.strip():
            cleaned_lines.append(redacted)
    tail = cleaned_lines[-max_lines:]
    while tail and len("\n".join(tail)) > max_chars:
        if len(tail) == 1:
            tail = [tail[0][-max_chars:]]
            break
        tail.pop(0)
    return "\n".join(tail)


def embedded_redactor_python(
    max_lines: int = MAX_DIAGNOSTIC_LINES,
    max_chars: int = MAX_DIAGNOSTIC_CHARS,
) -> str:
    """Return a self-contained stdlib Python snippet using this module's exact rules."""
    from pathlib import Path

    source = Path(__file__).read_text(encoding="utf-8")
    body = source.split("\ndef embedded_redactor_python(", 1)[0].rstrip()
    return (
        f"{body}\n\n"
        "if __name__ == '__main__':\n"
        "    import pathlib, sys\n"
        "    log_path = pathlib.Path(sys.argv[1])\n"
        "    if log_path.is_file():\n"
        "        data = log_path.read_bytes()[-65536:].decode('utf-8', errors='replace')\n"
        f"        summary = redact_deploy_log(data, max_lines={int(max_lines)}, max_chars={int(max_chars)})\n"
        "        if summary:\n"
        "            print(summary)\n"
    )
