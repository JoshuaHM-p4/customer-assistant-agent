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

## Agent Tools

The agent accesses tools via the MCP Gateway. Tools are grouped by Lambda target.

### data_lookup (Lambda: `workshop-data-lookup`)

#### Data Query Tools

| Tool | Description | Required Params |
|------|-------------|-----------------|
| `order_lookup` | Look up orders for a customer, optionally by product | `customer_id` |
| `user_lookup` | Get customer info by ID | `customer_id` |
| `product_lookup` | Get product info by ID | `product_id` |
| `list_products` | List all products or filter by category | (none, optional `category`) |
| `search_users_by_name` | Find customers by name (contains match) | `name` |
| `find_returned_products` | All orders with RETURNED status, enriched with product names | (none) |
| `get_orders_by_status` | Filter orders by status (DELIVERED, SHIPPED, RETURNED, REFUNDED, etc.) | `status` |
| `get_latest_refunded_order` | Most recent REFUNDED order with product name | (none) |
| `check_stock_and_alternatives` | Check stock for a product; if zero inventory, returns 2-3 in-stock alternatives from the same category | `product_id` |
| `get_customer_spend_tier` | Calculate customer loyalty tier (Bronze/Silver/Gold/Platinum) from total order spend | `customer_id` |
| `list_customers` | List all customers in the database (returns customer_id, name, country_code) | (none) |

#### Order Management Tools

| Tool | Description | Required Params |
|------|-------------|-----------------|
| `create_order` | Create a new order for a customer (verifies customer/product exist, uses product price) | `customer_id`, `product_id` |
| `cancel_order` | Cancel an order (only for orders not yet delivered/returned/refunded) | `customer_id`, `product_id` |
| `process_refund` | Mark an order as REFUNDED and return the refund amount (only DELIVERED/RETURNED/OPENED orders) | `customer_id`, `product_id` (optional `reason`) |
| `update_order_status` | Change an order's status (valid: ORDERED, SHIPPED, DELIVERED, OPENED, RETURNED, REFUNDED, CANCELLED) | `customer_id`, `product_id`, `new_status` |
| `generate_return_label` | Generate a unique return shipping label with drop-off instructions | `customer_id`, `product_id` |
| `create_product` | Add a new product to the catalog (auto-generates product_id like P-015) | `product_name`, `product_category`, `price` (optional `provider`, `inventory`) |

### policy_retrieval (Lambda: `workshop-policy-retrieval`)

| Tool | Description | Required Params |
|------|-------------|-----------------|
| `policy_retrieval` | Retrieve return/refund policy from Bedrock Knowledge Base with optional country filter | `query` (optional `country`) |
| `verify_return_eligibility` | Check if an order is eligible for return — looks up purchase date, product category, then queries KB for return window policy | `customer_id`, `product_id` (optional `country`) |
| `troubleshoot_product_issue` | Retrieve troubleshooting steps from the KB for a product issue | `product_id` (optional `issue`) |

### Adding New Tools

To add a tool to an existing Lambda:

```bash
# 1. Edit lambda_functions/<name>/handler.py — add function + TOOL_HANDLERS entry
# 2. Update AgentCoreProject/.tool_specs/<name>.json — add tool to array
# 3. Redeploy Lambda:
cd lambda_functions/<name>/package && zip -r /tmp/<name>.zip .
aws lambda update-function-code --function-name workshop-<name> --zip-file fileb:///tmp/<name>.zip --region us-west-2 --no-cli-pager
# 4. Redeploy AgentCore:
cd AgentCoreProject && agentcore deploy --yes
```

To scaffold a brand new Lambda tool:

```bash
./scripts/add_tool.sh <tool_name> [--lambda-arn <arn>]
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
