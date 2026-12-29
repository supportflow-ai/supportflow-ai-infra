"""Smoke mức infra trên localhost cô lập. Không cấp quyền promote."""
import argparse
import http.client
import json
import os
import re
import subprocess
from pathlib import Path
from uuid import UUID

DECISIONS = {"Accept": "Accepted", "Reject": "Rejected", "Override": "Overridden"}


def payload(name, item):
    revision = item["revision"]
    if type(revision) is not int or not 0 < revision < 2**32:
        raise ValueError("revision")
    data = dict(decision={"Accept": 1, "Override": 2, "Reject": 3}[name], expectedRevision=revision, analysisId=str(UUID(item["analysisId"])))
    if name != "Accept":
        data["reason"] = "Kiểm thử P0"
    if name == "Override":
        data.update(impact=2, urgency=2, categoryId=item["categoryId"])
    return data


def snapshot(config, ticket, analysis, require_severity=False):
    # Chỉ nội suy UUID đã chuẩn hóa, mật khẩu qua PGPASSFILE.
    severity = """
      AND (SELECT count(DISTINCT s.type) FROM public.ai_suggestions s
           WHERE s.analysis_id=a.id AND s.type IN ('Impact','Urgency')
             AND s.suggested_value IN ('Low','Medium','High')) = 2
    """ if require_severity else ""
    sql = f"""
    SELECT a.decision, t.xmin::text,
           (SELECT count(*) FROM public.ticket_comments WHERE ticket_id=t."Id"),
           coalesce(a.decided_by::text, '')
    FROM public.ai_analyses a JOIN public.tickets t ON a.ticket_id=t."Id"
    WHERE a.id='{UUID(analysis)}' AND t."Id"='{UUID(ticket)}' AND a.succeeded
      AND current_database()='{config["database"]}'
      {severity}
    """
    return subprocess.check_output(
        ["psql", "-XAtw", "-h", "127.0.0.1", "-p", str(config["dbPort"]),
         "-d", config["database"], "-v", "ON_ERROR_STOP=1", "-c", sql],
        env={**os.environ, "PGHOSTADDR": "127.0.0.1"},
        text=True, timeout=10, stderr=subprocess.DEVNULL,
    ).strip().split("|")


def run(config):
    if not re.fullmatch(r"p0_test_[a-z0-9_]{1,40}", config["database"]):
        raise ValueError("database")
    if os.getenv("PGSERVICE") or os.getenv("PGHOSTADDR"):
        raise ValueError("PGSERVICE/PGHOSTADDR")
    actor = str(UUID(config["agentId"]))
    cases = config["cases"]
    if set(cases) != set(DECISIONS) or len({UUID(x["ticketId"]) for x in cases.values()}) != 3:
        raise ValueError("fixtures")
    jobs = []
    for name, outcome in DECISIONS.items():
        item = cases[name]
        ticket = str(UUID(item["ticketId"]))
        body = payload(name, item)
        revision = str(item["revision"])
        if snapshot(config, ticket, body["analysisId"], name == "Accept") != ["Pending", revision, "0", ""]:
            raise ValueError("fixture")
        jobs.append((ticket, body, outcome, revision))

    for ticket, body, outcome, revision in jobs:
        previous = None
        for _ in range(2):
            conn = http.client.HTTPConnection("127.0.0.1", int(config["apiPort"]), timeout=10)
            try:
                conn.request("POST", f"/api/tickets/{ticket}/triage/decision", json.dumps(body),
                             {"Content-Type": "application/json",
                              "Authorization": "Bearer " + os.environ["P0_AGENT_JWT"]})
                if conn.getresponse().status != 200:
                    raise RuntimeError("HTTP")
            finally:
                conn.close()
            row = snapshot(config, ticket, body["analysisId"])
            decision, current, comments, reviewer = row
            rejected = outcome == "Rejected"
            if (decision != outcome or reviewer != actor or (current == revision) != rejected
                    or comments != ("0" if rejected else "1") or previous and row != previous):
                raise RuntimeError("audit")
            previous = row
    return {"level": "infra", "decisions": list(DECISIONS), "replay": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixtures", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(json.loads(args.fixtures.read_text(encoding="utf-8")))))
    except Exception:
        raise SystemExit("Smoke P0 thất bại. Kiểm tra fixture, HTTP và audit.") from None
