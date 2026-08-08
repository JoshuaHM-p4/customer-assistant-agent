# Customer Assistant Agent — Returns & Refunds

An AI-powered Returns & Refunds Assistant built with the [Strands Agents SDK](https://github.com/strands-agents/sdk-python) and deployed to AWS via [Amazon Bedrock AgentCore](https://aws.amazon.com/bedrock/agentcore/).

The assistant helps administrators look up orders, check return eligibility, calculate refunds, and answer policy questions through conversational AI.

## Architecture

```
┌─────────────────┐       ┌──────────────────────────┐
│  Streamlit UI   │──────▶│  AgentCore Runtime       │
│  (Cognito auth) │◀──────│  (Strands Agent)         │
└─────────────────┘       └────────┬─────────────────┘
                                   │ MCP Gateway
                     ┌─────────────┼─────────────────┐
                     ▼                               ▼
          ┌──────────────────┐            ┌──────────────────┐
          │  data_lookup λ   │            │ policy_retrieval λ│
          │  (DynamoDB)      │            │ (Bedrock KB)      │
          └──────────────────┘            └──────────────────┘
```

**Components:**

| Directory | Purpose |
|-----------|---------|
| `AgentCoreProject/` | AgentCore configuration, CDK infra, and agent application code |
| `AgentCoreProject/app/CustomerAssistantAgent/` | Strands agent entrypoint and modules |
| `lambda_functions/` | Lambda handlers for data lookup and policy retrieval tools |
| `streamlit-ui/` | Chat UI with Cognito authentication |
| `cognito_config.json` | Cognito pool and OAuth settings for the gateway |

## Prerequisites

- Python 3.12+
- AWS CLI configured with credentials for `us-west-2`
- [AgentCore CLI](https://docs.aws.amazon.com/bedrock/latest/userguide/agentcore-cli.html) installed
- Node.js 18+ (for CDK deployment)
- [uv](https://docs.astral.sh/uv/) (Python package manager, used by the agent app)

## Quickstart — Local Development

### 1. Agent App

```bash
cd AgentCoreProject/app/CustomerAssistantAgent

# Create venv and install deps
uv sync

# Set required env vars (or use .env.local in agentcore/)
export AGENTCORE_MEMORY_ID="AgentCoreProject_CustomerAssistantMemory-UtpO49D6cU"
export GATEWAY_URL="<your-gateway-url>"
export GATEWAY_CLIENT_ID="<client-id>"
export GATEWAY_CLIENT_SECRET="<client-secret>"
export GATEWAY_TOKEN_ENDPOINT="<token-endpoint>"
export GATEWAY_SCOPE="gateway/invoke"

# Run locally with hot-reload
agentcore dev
```

### 2. Streamlit UI

```bash
cd streamlit-ui
pip install -r requirements.txt
streamlit run streamlit_app.py
```

The UI authenticates via Cognito then streams responses from the deployed AgentCore runtime.

## Deployment

### Deploy via AgentCore CLI

```bash
cd AgentCoreProject/agentcore

# Validate configuration
agentcore validate

# Deploy agent, memory, gateway, and credentials to AWS
agentcore deploy
```

### Deploy Lambda Functions

Package and deploy each Lambda independently (or use your preferred IaC):

```bash
cd lambda_functions/data_lookup
pip install -r requirements.txt -t package/
cp handler.py package/
# zip and deploy to AWS Lambda (function name: workshop-data-lookup)
```

Repeat for `lambda_functions/policy_retrieval` (function name: `workshop-policy-retrieval`).

### Deploy CDK Stack (alternative)

```bash
cd AgentCoreProject/agentcore/cdk
npm install
npx cdk deploy
```

## Project Configuration

- `AgentCoreProject/agentcore/agentcore.json` — Declarative spec for runtimes, memories, gateways, and credentials
- `AgentCoreProject/agentcore/aws-targets.json` — Target AWS account and region
- `AgentCoreProject/.tool_specs/` — JSON tool schemas for the gateway targets

## Key Technologies

- **Strands Agents SDK** — Agent orchestration and tool execution
- **Amazon Bedrock AgentCore** — Managed agent runtime with memory, gateway, and observability
- **AWS Lambda** — Serverless tool handlers (DynamoDB lookups, Knowledge Base retrieval)
- **Amazon Bedrock Knowledge Bases** — RAG-based policy retrieval
- **Amazon Cognito** — Authentication for the UI and gateway
- **Streamlit** — Chat interface

## License

This project is provided as an educational demo.
