import json
import sys
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import monitor


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def read(self, _limit=None):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.checks = {check.id: check for check in monitor.CHECKS}

    def test_health_needs_ok_true_json(self):
        with mock.patch.object(
            monitor.urllib.request, "urlopen", return_value=FakeResponse(200, b'{"ok": true}')
        ):
            result = monitor.probe(self.checks["api"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 200)
        self.assertIsNone(result["detail"])

    def test_health_rejects_a_200_that_does_not_report_ok(self):
        with mock.patch.object(
            monitor.urllib.request, "urlopen", return_value=FakeResponse(200, b'{"ok": false}')
        ):
            result = monitor.probe(self.checks["api"])
        self.assertFalse(result["ok"])
        self.assertIn("did not report ok", result["detail"])

    def test_mcp_probe_posts_initialize_and_checks_for_a_result(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "fogless"}}}).encode()
        with mock.patch.object(
            monitor.urllib.request, "urlopen", return_value=FakeResponse(200, body)
        ) as urlopen:
            result = monitor.probe(self.checks["mcp"])
        request = urlopen.call_args.args[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.data, monitor.MCP_REQUEST)
        self.assertTrue(result["ok"])

    def test_mcp_probe_accepts_zero_trust_jsonrpc_401_challenge(self):
        import io
        body = json.dumps(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Fogless needs an API key."}}
        ).encode()
        error = urllib.error.HTTPError(
            self.checks["mcp"].url, 401, "Unauthorized", {}, io.BytesIO(body)
        )
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=error):
            result = monitor.probe(self.checks["mcp"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 401)
        self.assertIsNone(result["detail"])

    def test_mcp_probe_rejects_non_jsonrpc_401(self):
        import io
        error = urllib.error.HTTPError(
            self.checks["mcp"].url, 401, "Unauthorized", {}, io.BytesIO(b"<html>blocked</html>")
        )
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=error):
            result = monitor.probe(self.checks["mcp"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 401)

    def test_http_503_is_recorded_without_raising(self):
        error = urllib.error.HTTPError(self.checks["website"].url, 503, "unavailable", {}, None)
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=error):
            result = monitor.probe(self.checks["website"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 503)
        self.assertEqual(result["detail"], "HTTP 503")

    def test_network_failure_is_recorded_without_status(self):
        error = urllib.error.URLError(TimeoutError("slow"))
        with mock.patch.object(monitor.urllib.request, "urlopen", side_effect=error):
            result = monitor.probe(self.checks["website"])
        self.assertFalse(result["ok"])
        self.assertIsNone(result["status"])
        self.assertEqual(result["detail"], "Request timed out")


class HistoryTests(unittest.TestCase):
    def test_merges_previous_checks_and_prunes_older_than_24_hours(self):
        now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        previous = {
            "history": [
                {"at": "2026-12-16T11:59:00Z", "results": {"website": True}},
                {"at": "2026-12-17T11:55:00Z", "results": {"website": False, "api": True}},
                {"at": "not-a-time", "results": {"website": True}},
                {"at": "2026-12-17T11:56:00Z", "results": {"website": "yes"}},
            ]
        }
        checks = [
            {"id": "website", "ok": False},
            {"id": "api", "ok": True},
            {"id": "sync", "ok": True},
            {"id": "mcp", "ok": True},
        ]
        status = monitor.build_status(now, checks, previous)

        self.assertEqual(status["generatedAt"], "2026-12-17T12:00:00Z")
        self.assertEqual(
            [entry["at"] for entry in status["history"]],
            ["2026-12-17T11:55:00Z", "2026-12-17T12:00:00Z"],
        )
        self.assertEqual(
            status["history"][-1]["results"],
            {"website": False, "api": True, "sync": True, "mcp": True},
        )
        self.assertEqual(status["intervalMinutes"], 5)
        self.assertEqual(status["checks"], checks)

    def test_replaces_same_timestamp_and_caps_history(self):
        now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        previous = {"history": [{"at": "2026-12-17T12:00:00Z", "results": {"website": True}}]}
        status = monitor.build_status(now, [{"id": "website", "ok": False}], previous)
        self.assertEqual(len(status["history"]), 1)
        self.assertFalse(status["history"][0]["results"]["website"])

        many = {
            "history": [
                {"at": monitor.utc_stamp(now - monitor.timedelta(minutes=5 * index)), "results": {"website": True}}
                for index in range(1, 400)
            ]
        }
        capped = monitor.build_status(now, [{"id": "website", "ok": True}], many)
        self.assertEqual(len(capped["history"]), monitor.MAX_HISTORY)
        self.assertEqual(capped["history"][-1]["at"], "2026-12-17T12:00:00Z")

    def test_invalid_previous_shape_starts_with_the_new_check_only(self):
        now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        status = monitor.build_status(now, [{"id": "website", "ok": True}], {"history": "nope"})
        self.assertEqual(len(status["history"]), 1)
        self.assertEqual(status["history"][0]["at"], "2026-12-17T12:00:00Z")


if __name__ == "__main__":
    unittest.main()
