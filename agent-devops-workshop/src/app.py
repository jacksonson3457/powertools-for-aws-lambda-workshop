"""AWS Lambda entry point for Atlas, Octank's operations agent."""

from __future__ import annotations

import json
import logging
import os
from typing import Any
from uuid import uuid4

from agent import diagnose_incident
from aws_durable_execution_sdk_python import (
    DurableContext,
    StepContext,
    durable_execution,
    durable_step,
)
from aws_durable_execution_sdk_python.config import Duration, WaitForCallbackConfig
from aws_durable_execution_sdk_python.types import WaitForCallbackContext
from aws_lambda_powertools.utilities.parser import parse
from aws_lambda_powertools.utilities.typing import LambdaContext
from contracts import IncidentEvent
from evaluator import evaluate_diagnosis
from evidence_gate import apply_evidence_gate
from observability import (
    flush_on_semantic_failure,
    logger,
    metrics,
    publish_attempt_count,
    publish_result_metrics,
    record_outcome,
    trace_agent_run,
    tracer,
)


# Allow Atlas's buffered DEBUG records through Lambda without enabling SDK debug logs.
logging.getLogger().setLevel(logging.INFO)


@durable_step
@metrics.log_metrics(capture_cold_start_metric=True)
def investigate(
    _context: StepContext,
    _lambda_context: LambdaContext,
    request: IncidentEvent,
    agent_run_id: str | None,
    revision_note: str | None,
    prior_attempts: int,
) -> dict[str, Any]:
    agent_run_id = agent_run_id or str(uuid4())
    agent_version = os.getenv("AGENT_VERSION", "v1")
    prompt_version = os.getenv("PROMPT_VERSION", "fast-path-v1")
    attempts = []

    def run_agent(missing_evidence: list[str] | None = None) -> dict[str, Any]:
        with logger.append_context_keys(agent_attempt=prior_attempts + len(attempts) + 1):
            try:
                diagnosis, result = diagnose_incident(
                    incident_id=request.incident_id,
                    agent_run_id=agent_run_id,
                    missing_evidence=missing_evidence,
                    revision_note=revision_note,
                )
                attempts.append(result)
                return diagnosis
            finally:
                # Flush with the attempt's log keys and the current invocation's X-Ray trace.
                logger.flush_buffer()

    with trace_agent_run(
        incident_id=request.incident_id,
        agent_run_id=agent_run_id,
        agent_version=agent_version,
        prompt_version=prompt_version,
    ):
        diagnosis = run_agent()
        evaluation = evaluate_diagnosis(diagnosis, incident_id=request.incident_id)
        diagnosis, evaluation = apply_evidence_gate(
            diagnosis, evaluation, run_agent, incident_id=request.incident_id
        )

        record_outcome(diagnosis=diagnosis, evaluation=evaluation)
        flush_on_semantic_failure(evaluation)
        publish_result_metrics(
            agent_results=attempts,
            diagnosis=diagnosis,
            evaluation=evaluation,
            include_attempt_count=False,
        )

    return {
        "agent_run_id": agent_run_id,
        "agent_version": agent_version,
        "prompt_version": prompt_version,
        "diagnosis": diagnosis,
        "evaluation": evaluation,
        "agent_attempts": prior_attempts + len(attempts),
    }


def read_decision(payload: str, *, passed: bool) -> tuple[str, str | None]:
    """Validate a callback, returning feedback for a replacement callback if invalid."""
    try:
        response = json.loads(payload)
    except (TypeError, ValueError):
        response = None

    if isinstance(response, dict):
        decision = response.get("decision")
        if decision == "reject":
            return "reject", None
        if decision == "approve":
            if passed:
                return "approve", None
            return "invalid", "The diagnosis failed validation. Send revise or reject."
        if decision == "revise":
            note = response.get("note")
            if isinstance(note, str) and note.strip():
                return "revise", note.strip()

    return "invalid", "Send approve, reject, or revise with a non-empty note."


@durable_step
def record_decision(
    _context: StepContext, decision: str, agent_attempts: int, passed: bool
) -> None:
    publish_attempt_count(attempts=agent_attempts, passed=passed)
    metrics.flush_metrics()
    logger.info(
        "Incident commander decision recorded",
        event="decision_recorded",
        decision=decision,
        agent_attempts=agent_attempts,
    )


@durable_execution
@logger.inject_lambda_context(clear_state=True, flush_buffer_on_uncaught_error=True)
@tracer.capture_lambda_handler(capture_response=False)
def lambda_handler(event: dict[str, Any], context: DurableContext) -> dict[str, Any]:
    request = parse(event=event, model=IncidentEvent)
    logger.append_keys(
        source=request.source,
        incident_id=request.incident_id,
        durable_execution_arn=context.execution_context.durable_execution_arn,
    )

    agent_run_id = request.agent_run_id
    revision_note = None
    agent_attempts = 0
    investigation_number = 0
    while True:
        investigation_number += 1
        investigation = context.step(
            investigate(context.lambda_context, request, agent_run_id, revision_note, agent_attempts),
            name=f"investigate-{investigation_number}",
        )
        agent_run_id = investigation["agent_run_id"]
        agent_attempts = investigation["agent_attempts"]
        evaluation = investigation["evaluation"]
        passed = (
            evaluation["passed"] and evaluation["evidence_gate"]["status"] != "failed_after_retry"
        )
        logger.append_keys(
            agent_run_id=agent_run_id,
            agent_version=investigation["agent_version"],
            prompt_version=investigation["prompt_version"],
        )

        decision_number = 0
        callback_feedback = None

        def log_callback(callback_id: str, _context: WaitForCallbackContext) -> None:
            logger.info(
                "Waiting for the incident commander's decision",
                event="awaiting_decision",
                callback_id=callback_id,
                investigation_number=investigation_number,
                agent_attempts=agent_attempts,
                evaluation_passed=passed,
                callback_feedback=callback_feedback,
            )

        while True:
            decision_number += 1
            payload = context.wait_for_callback(
                submitter=log_callback,
                name=f"decision-{investigation_number}-{decision_number}",
                config=WaitForCallbackConfig(timeout=Duration.from_hours(24)),
            )
            decision, note = read_decision(payload, passed=passed)
            if decision != "invalid":
                break
            callback_feedback = note

        if decision != "revise":
            break
        revision_note = note

    context.step(record_decision(decision, agent_attempts, passed), name="record-decision")
    body = {
        "incident_id": request.incident_id,
        "source": request.source,
        "decision": decision,
        **investigation,
    }
    if decision == "reject":
        body.pop("diagnosis")
    return {
        "statusCode": 200 if decision == "approve" else 409,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }
