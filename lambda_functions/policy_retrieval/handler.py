"""
Lambda function for AgentCore Gateway: retrieves return policies from
the Bedrock Knowledge Base using the Bedrock Agent Runtime retrieve API.

The Knowledge Base ID is read from SSM parameter /app/workshop/kb/knowledge-base-id.
"""

import boto3

# Initialize clients for us-west-2
ssm = boto3.client("ssm", region_name="us-west-2")
bedrock_agent_runtime = boto3.client("bedrock-agent-runtime", region_name="us-west-2")

# Delimiter used by AgentCore Gateway to prefix tool names with target name
TOOL_NAME_DELIMITER = "___"

# Cache the Knowledge Base ID after first lookup
_kb_id: str | None = None


def get_knowledge_base_id() -> str:
    """Fetch the Knowledge Base ID from SSM Parameter Store (cached)."""
    global _kb_id
    if _kb_id is None:
        response = ssm.get_parameter(Name="/app/workshop/kb/knowledge-base-id")
        _kb_id = response["Parameter"]["Value"]
    return _kb_id


def policy_retrieval(event: dict) -> dict:
    """Retrieve return policy information from the Knowledge Base."""
    query = event.get("query", "")
    country = event.get("country")

    if not query:
        return {"error": "query is required"}

    kb_id = get_knowledge_base_id()

    # Build retrieval configuration with optional metadata filter
    retrieval_config: dict = {
        "vectorSearchConfiguration": {
            "numberOfResults": 5,
        }
    }

    # If a country code is provided, filter results by country metadata
    if country:
        retrieval_config["vectorSearchConfiguration"]["filter"] = {
            "equals": {"key": "country", "value": country.upper()}
        }

    response = bedrock_agent_runtime.retrieve(
        knowledgeBaseId=kb_id,
        retrievalQuery={"text": query},
        retrievalConfiguration=retrieval_config,
    )

    # Format results into a readable response
    results = []
    for result in response.get("retrievalResults", []):
        content = result.get("content", {}).get("text", "")
        score = result.get("score", 0)
        metadata = result.get("metadata", {})
        source = result.get("location", {}).get("s3Location", {}).get("uri", "unknown")

        results.append({
            "text": content,
            "score": round(score, 4),
            "country": metadata.get("country", "unknown"),
            "source": source,
        })

    if not results:
        return {"message": "No relevant policy information found for the given query."}

    return {"policies": results}


def lambda_handler(event, context):
    """
    Entry point for the Lambda function.

    The AgentCore Gateway passes:
      - event: dict of input properties from the tool schema
      - context.client_context.custom: metadata including bedrockAgentCoreToolName
    """
    # Extract the tool name from context, stripping the target prefix
    original_tool_name = context.client_context.custom["bedrockAgentCoreToolName"]
    if TOOL_NAME_DELIMITER in original_tool_name:
        tool_name = original_tool_name[
            original_tool_name.index(TOOL_NAME_DELIMITER) + len(TOOL_NAME_DELIMITER) :
        ]
    else:
        tool_name = original_tool_name

    if tool_name == "policy_retrieval":
        return policy_retrieval(event)

    return {"error": f"Unknown tool: {tool_name}"}
