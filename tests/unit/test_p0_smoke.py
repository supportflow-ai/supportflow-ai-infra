import unittest
from unittest.mock import patch
from uuid import uuid4

from scripts import p0_smoke as smoke


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.actor = str(uuid4())
        self.config = dict(database="p0_test_x", agentId=self.actor, apiPort=1234, dbPort=5432, cases={
            key: dict(ticketId=str(uuid4()), analysisId=str(uuid4()), revision=9, categoryId="NET")
            for key in smoke.DECISIONS
        })

    def test_replay(self):
        rows = [["Pending", "9", "0", ""]] * 3
        for state in smoke.DECISIONS.values():
            rejected = state == "Rejected"
            rows.extend([[state, "9" if rejected else "10", "0" if rejected else "1", self.actor]] * 2)
        with patch.object(smoke, "snapshot", side_effect=rows), patch(
            "http.client.HTTPConnection"
        ) as client, patch.dict("os.environ", P0_AGENT_JWT="dummy"):
            client.return_value.getresponse.return_value.status = 200
            self.assertEqual(smoke.run(self.config)["level"], "infra")
            calls = client.return_value.request.call_args_list
            self.assertEqual(len(calls), 6)
            self.assertIn("reason", calls[2].args[2])
            self.assertIn("urgency", calls[4].args[2])
            rows[-1] = ["Overridden", "11", "2", self.actor]
            with patch.object(smoke, "snapshot", side_effect=rows), self.assertRaises(RuntimeError):
                smoke.run(self.config)

    def test_refuse_wrong_database(self):
        self.config["database"] = "production"
        with self.assertRaises(ValueError):
            smoke.run(self.config)

    def test_accept_requires_complete_suggestion_before_first_write(self):
        with patch.object(smoke, "snapshot", return_value=[""]) as snapshot, patch(
            "http.client.HTTPConnection"
        ) as client:
            with self.assertRaisesRegex(ValueError, "fixture"):
                smoke.run(self.config)
            self.assertIs(snapshot.call_args.args[-1], True)
            client.assert_not_called()

    def test_snapshot_uses_case_sensitive_ticket_key(self):
        with patch("subprocess.check_output", return_value="Pending|9|0|") as sql:
            smoke.snapshot(self.config, str(uuid4()), str(uuid4()), True)
            query = sql.call_args.args[0][-1]
            self.assertEqual(query.count('t."Id"'), 3)
            self.assertIn("('Impact','Urgency')", query)
            self.assertNotIn("t.id", query)
