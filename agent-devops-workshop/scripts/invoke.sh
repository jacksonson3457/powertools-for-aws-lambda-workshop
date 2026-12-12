#!/usr/bin/env bash
# Start an Atlas investigation and print its durable execution ARN.
set -euo pipefail

STACK_NAME="${STACK_NAME:-opn401-atlas}"
AWS_REGION="${AWS_REGION:-$(aws configure get region 2>/dev/null || echo us-west-2)}"
EVENT_FILE="${1:-events/incident-001.json}"
OUTPUT_FILE="${OUTPUT_FILE:-/tmp/opn401-response.json}"

cd "$(dirname "$0")/.."

FUNCTION_ALIAS_ARN="$(
  aws cloudformation describe-stacks \
    --stack-name "$STACK_NAME" \
    --region "$AWS_REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='OperationsAgentAliasArn'].OutputValue | [0]" \
    --output text
)"

if [[ -z "$FUNCTION_ALIAS_ARN" || "$FUNCTION_ALIAS_ARN" == None ]]; then
  echo "Atlas live alias is missing from stack $STACK_NAME." >&2
  exit 1
fi

EXECUTION_ARN="$(
  aws lambda invoke \
    --function-name "$FUNCTION_ALIAS_ARN" \
    --invocation-type Event \
    --region "$AWS_REGION" \
    --cli-binary-format raw-in-base64-out \
    --payload "fileb://${EVENT_FILE}" \
    --query DurableExecutionArn \
    --output text \
    "$OUTPUT_FILE"
)"

if [[ -z "$EXECUTION_ARN" || "$EXECUTION_ARN" == None ]]; then
  echo "Lambda did not return a durable execution ARN." >&2
  exit 1
fi

printf '%s\n' "$EXECUTION_ARN"
