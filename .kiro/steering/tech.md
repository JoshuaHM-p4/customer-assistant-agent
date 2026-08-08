# Tech Stack

## Core Technologies
- **Language:** Python 3.12+
- **Agent Framework:** Strands Agents SDK (`strands-agents`)
- **Deployment:** AWS AgentCore CLI
- **Cloud Provider:** AWS (target region: `us-west-2`)

## Key Libraries
- `strands-agents` — Agent orchestration, tool definitions, and runtime
- `agentcore` CLI — Packaging and deploying agents to AWS AgentCore

## Conventions

### Python Style
- Use type hints on all function signatures and return types
- Include educational inline comments explaining key logic
- Keep code minimal and focused on demonstrating core concepts
- Follow AWS best practices and official documentation patterns

### Agent Patterns
- Define tools using the Strands `@tool` decorator pattern
- Keep tool functions small and single-purpose

### AWS
- All AWS operations must target the `us-west-2` region
- Follow AWS SDK best practices (proper error handling, IAM least-privilege)

### agentcore.json
- **ALWAYS** run `agentcore validate` after editing `agentcore.json`
- Runtime `envVars` are arrays of name/value objects:
  ```json
  "envVars": [{ "name": "KEY", "value": "VALUE" }]
  ```
- **NEVER** write `${SHELL_VARIABLE}` or `${PARAM}` placeholders into `agentcore.json`. The CLI does not expand environment variables in this file — placeholders propagate verbatim into the deployed CDK stack and the runtime IAM policy, producing `AccessDenied` errors at invoke time. Resolve the variable yourself first (e.g. run the lookup CLI command to get the real memory ID) and write the literal value into `agentcore.json`.

### Research Before Writing Code
- Always look up the most up-to-date AWS and Strands Agents documentation using MCP tools before writing code
- Do not rely on prior knowledge for AgentCore or Strands APIs — search docs first

## Common Commands

```bash
# Install dependencies
pip install strands-agents

# Run the agent locally
python main.py

# AWS CLI commands (always include --no-cli-pager)
aws <service> <command> --region us-west-2 --no-cli-pager

# AgentCore CLI — deploy agent
agentcore deploy
```
