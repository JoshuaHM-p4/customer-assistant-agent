# Add Tool to Agent

When the user asks to add a new tool to the agent, follow this workflow exactly.

## Determine the Type

1. **New Lambda** — A brand new Lambda function + gateway target (tool doesn't exist yet anywhere)
2. **Existing Lambda** — Adding a tool to an already-deployed Lambda (e.g. adding a function to `data_lookup`)

---

## Flow A: New Lambda Tool

1. Create `lambda_functions/<tool_name>/handler.py` with:
   - Routing boilerplate (TOOL_NAME_DELIMITER parsing, TOOL_HANDLERS dict)
   - The tool function skeleton with proper type hints
   - DynamoDB/boto3 client initialization as needed
2. Create `lambda_functions/<tool_name>/requirements.txt`
3. Create `AgentCoreProject/.tool_specs/<tool_name>.json` as a JSON array with the tool schema
4. Copy spec to `AgentCoreProject/tool_specs/<tool_name>.json`
5. Inform the user they need to:
   - Deploy the Lambda to AWS (provide the zip + deploy commands)
   - Run `./scripts/add_tool.sh <tool_name> --lambda-arn <arn>` to register the gateway target
   - Run `agentcore deploy --yes` from `AgentCoreProject/`

---

## Flow B: Add Tool to Existing Lambda

1. **Edit the handler** — Add the new function to `lambda_functions/<existing_lambda>/handler.py`:
   - Write the function with proper type hints and docstring
   - Add it to the `TOOL_HANDLERS` dict
2. **Update the tool spec** — Add the new tool object to `AgentCoreProject/.tool_specs/<existing_lambda>.json` array
3. **Copy spec** to `AgentCoreProject/tool_specs/<existing_lambda>.json`
4. **Package and redeploy the Lambda**:
   ```bash
   rm -rf lambda_functions/<name>/package
   pip install -r lambda_functions/<name>/requirements.txt -t lambda_functions/<name>/package/ -q
   cp lambda_functions/<name>/handler.py lambda_functions/<name>/package/handler.py
   cd lambda_functions/<name>/package && zip -r /tmp/<name>.zip .
   aws lambda update-function-code --function-name workshop-<name> --zip-file fileb:///tmp/<name>.zip --region us-west-2 --no-cli-pager
   ```
5. **Redeploy AgentCore** (gateway picks up updated tool spec):
   ```bash
   cd AgentCoreProject && agentcore deploy --yes
   ```
6. Clean up temp files (zip, package directory)

---

## Tool Spec Format

Tool specs are JSON arrays in `AgentCoreProject/.tool_specs/<name>.json`:

```json
[
  {
    "name": "tool_name",
    "description": "Clear description of what the tool does and when to use it",
    "inputSchema": {
      "type": "object",
      "properties": {
        "param_name": {
          "type": "string",
          "description": "What this parameter is"
        }
      },
      "required": ["param_name"]
    }
  }
]
```

## Handler Pattern

All Lambda handlers follow this routing pattern:

```python
TOOL_NAME_DELIMITER = "___"

TOOL_HANDLERS = {
    "tool_name": tool_function,
}

def lambda_handler(event, context):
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
```

## Key Rules

- All AWS operations target `us-west-2`
- Tool functions must have type hints and docstrings
- The gateway target for an existing Lambda does NOT need updating — just redeploy AgentCore so it picks up the changed tool spec file
- Always clean up zip/package artifacts after deployment
- DynamoDB table names in this project: `workshop-orders`, `workshop-customers`, `workshop-products`
- Lambda role has: GetItem, Query, Scan, BatchGetItem, PutItem, UpdateItem on `workshop-*` tables
- Order management tools (create, cancel, refund, update_status) require PutItem/UpdateItem permissions
- Mixed tools (verify_return_eligibility, troubleshoot_product_issue) live in the `policy_retrieval` Lambda because they need KB access
