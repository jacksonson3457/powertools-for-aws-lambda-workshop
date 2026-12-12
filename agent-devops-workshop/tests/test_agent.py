"""Offline checks for the agent module: prompts, incident loading, tools."""

import json
import os
import unittest
from unittest.mock import patch

import _paths  # noqa: F401
import agent
import tools
from contracts import ROOT_CAUSE_CODES


class PromptTests(unittest.TestCase):
    def test_both_prompt_versions_exist_and_share_the_contract(self):
        self.assertEqual(set(agent.PROMPTS), {"fast-path-v1", "evidence-first-v2"})
        for version, prompt in agent.PROMPTS.items():
            self.assertIn("root_cause_code", prompt, version)
            for code in ROOT_CAUSE_CODES:
                self.assertIn(code, prompt, f"{version} must list the taxonomy")

    def test_fast_path_prompt_describes_a_policy_not_an_answer(self):
        prompt = agent.PROMPTS["fast-path-v1"]
        self.assertIn("Known patterns", prompt)
        self.assertIn("stop", prompt.lower())
        # The prompt must never tell the model what to return for this incident.
        self.assertNotIn("return root_cause_code", prompt.lower())
        self.assertNotIn("0.92", prompt)

    def test_prompt_version_comes_from_the_environment(self):
        os.environ["PROMPT_VERSION"] = "evidence-first-v2"
        try:
            self.assertIn("evidence-first-v2", agent.system_prompt())
            os.environ["PROMPT_VERSION"] = "nope"
            with self.assertRaises(ValueError):
                agent.system_prompt()
        finally:
            os.environ.pop("PROMPT_VERSION", None)

    def test_retry_prompt_lists_missing_evidence(self):
        incident = agent.load_incident("INC-2026-001")
        prompt = agent.build_prompt(incident, ["deployments", "logs"])
        self.assertIn("lacked these evidence sources: deployments, logs", prompt)
        self.assertNotIn("lacked", agent.build_prompt(incident, None))

    def test_unknown_incident_raises(self):
        with self.assertRaises(ValueError):
            agent.load_incident("INC-0000")


class ToolTests(unittest.TestCase):
    def test_tools_are_read_only_and_cite_their_source(self):
        for tool_fn, expected in (
            (tools.get_metrics, "metrics"),
            (tools.search_logs, "logs"),
            (tools.get_recent_deployments, "deployments"),
            (tools.read_runbook, "runbook"),
        ):
            payload = json.loads(tool_fn("checkout-api"))
            self.assertEqual(payload["source"], expected)

    def test_search_logs_filters_and_falls_back(self):
        matched = json.loads(tools.search_logs("checkout-api", "timed out"))
        self.assertEqual(len(matched["data"]["entries"]), 1)
        self.assertIsNone(matched["note"])

        fallback = json.loads(tools.search_logs("checkout-api", "throttl"))
        self.assertEqual(len(fallback["data"]["entries"]), 3)
        self.assertIn("No entries matched", fallback["note"])

    def test_incident_data_tells_the_real_story(self):
        metrics = json.loads(tools.get_metrics("checkout-api"))["data"]
        deployments = json.loads(tools.get_recent_deployments("checkout-api"))["data"]
        self.assertEqual(metrics["orders_table"]["throttled_requests"], 0)
        change = deployments["deployments"][0]["configuration_changes"]["PAYMENT_TIMEOUT_MS"]
        self.assertEqual((change["before"], change["after"]), ("800", "80"))

    def test_second_incident_reads_its_own_logs_and_deployments(self):
        incident_id = "INC-2026-002"
        logs = json.loads(tools.search_logs("checkout-api", "401", incident_id=incident_id))
        deployments = json.loads(tools.get_recent_deployments("checkout-api", incident_id=incident_id))
        self.assertTrue(any(entry["http_status"] == 401 for entry in logs["data"]["entries"]))
        self.assertEqual(deployments["data"]["deployments"], [])

    def test_secret_tool_returns_only_rotation_and_expiry_metadata(self):
        fixture = {
            "service": "checkout-api",
            "secrets": [{
                "name": "checkout/payment-provider/api-key",
                "last_rotated_at": "2026-09-13T09:00:00Z",
                "rotation_policy_days": 30,
                "provider_expiry_days": 30,
                "value": "test-value",
            }],
        }
        with patch.object(tools, "_load_json", return_value=fixture):
            payload = json.loads(tools.get_secret_metadata("checkout-api"))
            other_service = json.loads(tools.get_secret_metadata("other-service"))
        self.assertEqual(payload["source"], "secrets")
        self.assertEqual(payload["data"]["secrets"], [{
            "name": "checkout/payment-provider/api-key",
            "last_rotated_at": "2026-09-13T09:00:00Z",
            "rotation_policy_days": 30,
            "provider_expiry_days": 30,
        }])
        self.assertEqual(other_service["data"]["secrets"], [])


if __name__ == "__main__":
    unittest.main()
