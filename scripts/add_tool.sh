#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
# add_tool.sh — Scaffold a new Lambda-backed tool for the agent gateway.
#
# Creates:
#   1. Lambda handler boilerplate   (lambda_functions/<name>/handler.py)
#   2. requirements.txt             (lambda_functions/<name>/requirements.txt)
#   3. Tool spec JSON               (AgentCoreProject/.tool_specs/<name>.json)
#   4. (Optional) Registers the gateway target if --lambda-arn is provided
#
# Usage:
#   ./scripts/add_tool.sh <tool_name> [--lambda-arn <arn>] [--gateway <name>]
#
# Examples:
#   # Scaffold only (no ARN yet):
#   ./scripts/add_tool.sh refund_calculator
#
#   # Scaffold + register gateway target:
#   ./scripts/add_tool.sh refund_calculator \
#     --lambda-arn arn:aws:lambda:us-west-2:881209948337:function:workshop-refund-calculator
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Parse arguments ──────────────────────────────────────────────────────────
TOOL_NAME=""
LAMBDA_ARN=""
GATEWAY_NAME="workshop-gateway"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --lambda-arn)
      LAMBDA_ARN="$2"
      shift 2
      ;;
    --gateway)
      GATEWAY_NAME="$2"
      shift 2
      ;;
    --help|-h)
      echo "Usage: $0 <tool_name> [--lambda-arn <arn>] [--gateway <name>]"
      echo ""
      echo "  tool_name    - Snake_case name for the tool (e.g. refund_calculator)"
      echo "  --lambda-arn - ARN of the deployed Lambda (optional, skips gateway registration if omitted)"
      echo "  --gateway    - Gateway to attach to (default: workshop-gateway)"
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
    *)
      TOOL_NAME="$1"
      shift
      ;;
  esac
done

if [ -z "$TOOL_NAME" ]; then
  echo "Error: tool_name is required."
  echo "Usage: $0 <tool_name> [--lambda-arn <arn>] [--gateway <name>]"
  exit 1
fi

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LAMBDA_DIR="$PROJECT_ROOT/lambda_functions/$TOOL_NAME"
TOOL_SPEC="$PROJECT_ROOT/AgentCoreProject/.tool_specs/${TOOL_NAME}.json"
AGENTCORE_DIR="$PROJECT_ROOT/AgentCoreProject/agentcore"

# ── 1. Create Lambda handler ─────────────────────────────────────────────────
if [ -d "$LAMBDA_DIR" ]; then
  echo "⚠️  Lambda directory already exists: lambda_functions/$TOOL_NAME"
else
  mkdir -p "$LAMBDA_DIR"

  cat > "$LAMBDA_DIR/handler.py" << 'PYEOF'
"""
Lambda function for AgentCore Gateway: <TOOL_NAME> tool.

The gateway invokes this function with the tool name in context.client_context.custom.
Event object contains the input properties from the tool schema.
"""

import json
import boto3

# Initialize AWS clients
# dynamodb = boto3.client("dynamodb", region_name="us-west-2")

TOOL_NAME_DELIMITER = "___"


def <TOOL_NAME>(event: dict) -> dict:
    """Implement your tool logic here."""
    # TODO: Add your tool implementation
    return {"message": "Not implemented yet"}


# Map tool names to handler functions
TOOL_HANDLERS = {
    "<TOOL_NAME>": <TOOL_NAME>,
}


def lambda_handler(event, context):
    """Entry point — routes to the correct tool handler."""
    original_tool_name = context.client_context.custom["bedrockAgentCoreToolName"]
    if TOOL_NAME_DELIMITER in original_tool_name:
        tool_name = original_tool_name[
            original_tool_name.index(TOOL_NAME_DELIMITER) + len(TOOL_NAME_DELIMITER):
        ]
    else:
        tool_name = original_tool_name

    handler = TOOL_HANDLERS.get(tool_name)
    if not handler:
        return {"error": f"Unknown tool: {tool_name}"}

    return handler(event)
PYEOF

  # Replace placeholder with actual tool name
  sed -i "s/<TOOL_NAME>/$TOOL_NAME/g" "$LAMBDA_DIR/handler.py"

  cat > "$LAMBDA_DIR/requirements.txt" << EOF
boto3>=1.35.0
EOF

  echo "✅ Created lambda_functions/$TOOL_NAME/"
fi

# ── 2. Create tool spec JSON ─────────────────────────────────────────────────
if [ -f "$TOOL_SPEC" ]; then
  echo "⚠️  Tool spec already exists: AgentCoreProject/.tool_specs/${TOOL_NAME}.json"
else
  cat > "$TOOL_SPEC" << EOF
[
  {
    "name": "$TOOL_NAME",
    "description": "TODO: Describe what this tool does",
    "inputSchema": {
      "type": "object",
      "properties": {
        "input_param": {
          "type": "string",
          "description": "TODO: Describe this parameter"
        }
      },
      "required": ["input_param"]
    }
  }
]
EOF

  echo "✅ Created AgentCoreProject/.tool_specs/${TOOL_NAME}.json"
fi

# ── 3. Register gateway target (only if ARN provided) ────────────────────────
if [ -n "$LAMBDA_ARN" ]; then
  echo "🔗 Adding gateway target..."
  cd "$AGENTCORE_DIR"

  agentcore add gateway-target \
    --gateway "$GATEWAY_NAME" \
    --name "$TOOL_NAME" \
    --type lambda-function-arn \
    --lambda-arn "$LAMBDA_ARN" \
    --tool-schema-file ".tool_specs/${TOOL_NAME}.json"

  echo ""
  echo "✅ Done! Next steps:"
  echo "   1. Edit lambda_functions/$TOOL_NAME/handler.py with your logic"
  echo "   2. Edit AgentCoreProject/.tool_specs/${TOOL_NAME}.json with proper schema"
  echo "   3. Run: cd AgentCoreProject/agentcore && agentcore deploy"
else
  echo ""
  echo "✅ Scaffolding complete! Next steps:"
  echo "   1. Edit lambda_functions/$TOOL_NAME/handler.py with your logic"
  echo "   2. Edit AgentCoreProject/.tool_specs/${TOOL_NAME}.json with proper schema"
  echo "   3. Deploy the Lambda to AWS"
  echo "   4. Register it:"
  echo "      ./scripts/add_tool.sh $TOOL_NAME --lambda-arn <your-lambda-arn>"
  echo "   5. Run: cd AgentCoreProject/agentcore && agentcore deploy"
fi
