"""
Lambda function for AgentCore Gateway: retrieves return policies from
the Bedrock Knowledge Base using the Bedrock Agent Runtime retrieve API.

The Knowledge Base ID is read from SSM parameter /app/workshop/kb/knowledge-base-id.
"""

import boto3
from datetime import datetime

# Initialize clients for us-west-2
ssm = boto3.client("ssm", region_name="us-west-2")
dynamodb = boto3.client("dynamodb", region_name="us-west-2")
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


def verify_return_eligibility(event: dict) -> dict:
    """Check if an order is eligible for return by comparing purchase date against policy return window."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")
    country = event.get("country")

    if not customer_id or not product_id:
        return {"error": "customer_id and product_id are required"}

    # Look up the order from DynamoDB
    order_response = dynamodb.get_item(
        TableName="workshop-orders",
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
    )
    order_item = order_response.get("Item")
    if not order_item:
        return {"error": f"No order found for customer {customer_id} and product {product_id}"}

    from boto3.dynamodb.types import TypeDeserializer
    deserializer = TypeDeserializer()
    order = {k: deserializer.deserialize(v) for k, v in order_item.items()}

    # Get product category
    prod_response = dynamodb.get_item(
        TableName="workshop-products",
        Key={"product_id": {"S": product_id}},
    )
    product = {}
    if prod_response.get("Item"):
        product = {k: deserializer.deserialize(v) for k, v in prod_response["Item"].items()}

    category = product.get("product_category", "electronics")
    purchased_date = order.get("purchased_date", "")

    # Query the KB for return window policy
    kb_id = get_knowledge_base_id()
    query = f"What is the return window for {category}?"

    retrieval_config: dict = {"vectorSearchConfiguration": {"numberOfResults": 3}}
    if country:
        retrieval_config["vectorSearchConfiguration"]["filter"] = {
            "equals": {"key": "country", "value": country.upper()}
        }

    kb_response = bedrock_agent_runtime.retrieve(
        knowledgeBaseId=kb_id,
        retrievalQuery={"text": query},
        retrievalConfiguration=retrieval_config,
    )

    policy_excerpts = []
    for result in kb_response.get("retrievalResults", []):
        text = result.get("content", {}).get("text", "")
        if text:
            policy_excerpts.append(text)

    # Calculate days since purchase
    days_since_purchase = None
    if purchased_date:
        try:
            purchase_dt = datetime.strptime(purchased_date, "%Y-%m-%d")
            days_since_purchase = (datetime.now() - purchase_dt).days
        except ValueError:
            pass

    return {
        "customer_id": customer_id,
        "product_id": product_id,
        "product_name": product.get("product_name", "Unknown"),
        "product_category": category,
        "purchased_date": purchased_date,
        "days_since_purchase": days_since_purchase,
        "order_status": order.get("status", "Unknown"),
        "policy_excerpts": policy_excerpts,
        "note": "Review the policy excerpts and days_since_purchase to determine eligibility.",
    }


def troubleshoot_product_issue(event: dict) -> dict:
    """Retrieve troubleshooting steps for a product from the Knowledge Base."""
    product_id = event.get("product_id")
    issue_description = event.get("issue", "")

    if not product_id:
        return {"error": "product_id is required"}

    # Look up the product to get its name and category
    from boto3.dynamodb.types import TypeDeserializer
    deserializer = TypeDeserializer()

    prod_response = dynamodb.get_item(
        TableName="workshop-products",
        Key={"product_id": {"S": product_id}},
    )
    product = {}
    if prod_response.get("Item"):
        product = {k: deserializer.deserialize(v) for k, v in prod_response["Item"].items()}

    product_name = product.get("product_name", "Unknown product")
    category = product.get("product_category", "electronics")

    # Build a search query targeting troubleshooting content
    query = f"troubleshooting steps for {category} {product_name}"
    if issue_description:
        query = f"{issue_description} troubleshooting {product_name} {category}"

    kb_id = get_knowledge_base_id()
    kb_response = bedrock_agent_runtime.retrieve(
        knowledgeBaseId=kb_id,
        retrievalQuery={"text": query},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 5}},
    )

    troubleshooting_steps = []
    for result in kb_response.get("retrievalResults", []):
        text = result.get("content", {}).get("text", "")
        score = result.get("score", 0)
        if text:
            troubleshooting_steps.append({"text": text, "relevance": round(score, 4)})

    return {
        "product_id": product_id,
        "product_name": product_name,
        "product_category": category,
        "issue": issue_description or "General troubleshooting",
        "troubleshooting_steps": troubleshooting_steps,
    }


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
    elif tool_name == "verify_return_eligibility":
        return verify_return_eligibility(event)
    elif tool_name == "troubleshoot_product_issue":
        return troubleshoot_product_issue(event)

    return {"error": f"Unknown tool: {tool_name}"}
