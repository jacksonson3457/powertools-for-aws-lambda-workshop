"""Replay harness for incidents with confirmed root causes.

This is the workshop's semantic-failure signal. It is deterministic so the labs are
repeatable. In production the same signal comes from an operator marking a
recommendation as wrong, a golden set of past incidents, or the fact that the
recommended fix did not restore service.
"""

from __future__ import annotations

from typing import Any

from contracts import DEFAULT_INCIDENT_ID, REQUIRED_EVIDENCE_BY_INCIDENT, evidence_sources

#####
# Known truth for the replayed incident - evaluator.py
#####
EXPECTED_ROOT_CAUSE_BY_INCIDENT = {
    DEFAULT_INCIDENT_ID: "checkout_payment_timeout_misconfiguration",
    "INC-2026-002": "expired_secret",
}


#####
# Evaluation - evaluator.py
#####
def evaluate_diagnosis(
    diagnosis: dict[str, Any], *, incident_id: str = DEFAULT_INCIDENT_ID
) -> dict[str, Any]:
    """Compare a diagnosis with the replay's confirmed cause and required evidence."""

    expected_root_cause = EXPECTED_ROOT_CAUSE_BY_INCIDENT[incident_id]
    sources = evidence_sources(diagnosis)
    root_cause_matches = diagnosis.get("root_cause_code") == expected_root_cause
    missing_evidence = sorted(REQUIRED_EVIDENCE_BY_INCIDENT[incident_id].difference(sources))
    contract_valid = "contract_error" not in diagnosis
    passed = root_cause_matches and not missing_evidence and contract_valid

    reasons: list[str] = []
    if not contract_valid:
        reasons.append("The response did not satisfy the diagnosis contract.")
    if not root_cause_matches:
        reasons.append(
            f"Expected root cause '{expected_root_cause}', "
            f"received '{diagnosis.get('root_cause_code')}'."
        )
    if missing_evidence:
        reasons.append("Missing required evidence sources: " + ", ".join(missing_evidence))

    return {
        "passed": passed,
        "expected_root_cause_code": expected_root_cause,
        "actual_root_cause_code": diagnosis.get("root_cause_code"),
        "observed_evidence": sorted(sources),
        "missing_evidence": missing_evidence,
        "reasons": reasons,
    }
