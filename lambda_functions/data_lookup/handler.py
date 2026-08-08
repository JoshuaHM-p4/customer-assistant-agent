"""
Lambda function for AgentCore Gateway: handles order, customer, and product lookups
from DynamoDB tables.

The gateway invokes this function with the tool name in context.client_context.custom.
Event object contains the input properties from the tool schema.
"""

import json
import boto3
from boto3.dynamodb.types import TypeDeserializer

# Initialize DynamoDB client for us-west-2
dynamodb = boto3.client("dynamodb", region_name="us-west-2")
deserializer = TypeDeserializer()

# Table names
ORDERS_TABLE = "workshop-orders"
CUSTOMERS_TABLE = "workshop-customers"
PRODUCTS_TABLE = "workshop-products"

# Delimiter used by AgentCore Gateway to prefix tool names with target name
TOOL_NAME_DELIMITER = "___"


def deserialize_item(item: dict) -> dict:
    """Convert DynamoDB item format to plain Python dict."""
    return {k: deserializer.deserialize(v) for k, v in item.items()}


def order_lookup(event: dict) -> dict:
    """Look up all orders for a customer, optionally filtered by product_id."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")

    if not customer_id:
        return {"error": "customer_id is required"}

    # If both keys provided, do a direct get_item
    if product_id:
        response = dynamodb.get_item(
            TableName=ORDERS_TABLE,
            Key={
                "customer_id": {"S": customer_id},
                "product_id": {"S": product_id},
            },
        )
        item = response.get("Item")
        if not item:
            return {"error": f"No order found for customer {customer_id} and product {product_id}"}
        return {"orders": [deserialize_item(item)]}

    # Query all orders for the customer (partition key only)
    response = dynamodb.query(
        TableName=ORDERS_TABLE,
        KeyConditionExpression="customer_id = :cid",
        ExpressionAttributeValues={":cid": {"S": customer_id}},
    )
    items = [deserialize_item(item) for item in response.get("Items", [])]
    if not items:
        return {"error": f"No orders found for customer {customer_id}"}
    return {"orders": items}


def user_lookup(event: dict) -> dict:
    """Retrieve customer information by customer_id."""
    customer_id = event.get("customer_id")
    if not customer_id:
        return {"error": "customer_id is required"}

    response = dynamodb.get_item(
        TableName=CUSTOMERS_TABLE,
        Key={"customer_id": {"S": customer_id}},
    )
    item = response.get("Item")
    if not item:
        return {"error": f"No customer found with ID: {customer_id}"}
    return {"customer": deserialize_item(item)}


def product_lookup(event: dict) -> dict:
    """Retrieve product information by product_id."""
    product_id = event.get("product_id")
    if not product_id:
        return {"error": "product_id is required"}

    response = dynamodb.get_item(
        TableName=PRODUCTS_TABLE,
        Key={"product_id": {"S": product_id}},
    )
    item = response.get("Item")
    if not item:
        return {"error": f"No product found with ID: {product_id}"}
    return {"product": deserialize_item(item)}


# Map tool names to handler functions
TOOL_HANDLERS = {
    "order_lookup": order_lookup,
    "user_lookup": user_lookup,
    "product_lookup": product_lookup,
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

    # Route to the appropriate handler
    handler = TOOL_HANDLERS.get(tool_name)
    if not handler:
        return {"error": f"Unknown tool: {tool_name}"}

    return handler(event)
