"""Require the incident's evidence sources and at least two independent sources."""

from __future__ import annotations

from typing import Any, Callable

from contracts import DEFAULT_INCIDENT_ID, REQUIRED_EVIDENCE_BY_INCIDENT, evidence_sources
from evaluator import evaluate_diagnosis

#####
# Evidence contract - evidence_gate.py
#####
MINIMUM_INDEPENDENT_SOURCES = 2

RetryAgent = Callable[[list[str]], dict[str, Any]]


def missing_requirements(
    diagnosis: dict[str, Any], *, incident_id: str = DEFAULT_INCIDENT_ID
) -> list[str]:
    """Return what the diagnosis still has to cite before it can be acted on."""

    sources = evidence_sources(diagnosis)
    missing = REQUIRED_EVIDENCE_BY_INCIDENT[incident_id] - sources
    if len(sources) < MINIMUM_INDEPENDENT_SOURCES:
        missing |= {"at_least_two_independent_sources"}
    return sorted(missing)


#####
# Gate - evidence_gate.py
#####
def apply_evidence_gate(
    diagnosis: dict[str, Any],
    evaluation: dict[str, Any],
    retry_agent: RetryAgent,
    *,
    incident_id: str = DEFAULT_INCIDENT_ID,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Enforce the evidence contract with exactly one bounded retry."""

    requirements = missing_requirements(diagnosis, incident_id=incident_id)
    if not requirements:
        evaluation["evidence_gate"] = {"status": "passed", "attempts": 1}
        return diagnosis, evaluation

    retry_diagnosis = retry_agent(requirements)
    retry_evaluation = evaluate_diagnosis(retry_diagnosis, incident_id=incident_id)
    retry_requirements = missing_requirements(retry_diagnosis, incident_id=incident_id)
    retry_evaluation["evidence_gate"] = {
        "status": "failed_after_retry" if retry_requirements else "passed_after_retry",
        "attempts": 2,
        "first_attempt": {
            "root_cause_code": diagnosis.get("root_cause_code"),
            "confidence": diagnosis.get("confidence"),
            "missing_requirements": requirements,
        },
    }
    return retry_diagnosis, retry_evaluation
