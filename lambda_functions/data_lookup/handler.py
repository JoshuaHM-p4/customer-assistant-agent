"""
Lambda function for AgentCore Gateway: handles order, customer, and product lookups
from DynamoDB tables.

The gateway invokes this function with the tool name in context.client_context.custom.
Event object contains the input properties from the tool schema.
"""

import json
import re
import uuid
from datetime import datetime, timezone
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
    """Look up all orders for a customer, optionally filtered by product_id. Enriches with product names."""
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
        orders = [deserialize_item(item)]
    else:
        # Query all orders for the customer (partition key only)
        response = dynamodb.query(
            TableName=ORDERS_TABLE,
            KeyConditionExpression="customer_id = :cid",
            ExpressionAttributeValues={":cid": {"S": customer_id}},
        )
        orders = [deserialize_item(item) for item in response.get("Items", [])]

    if not orders:
        return {"error": f"No orders found for customer {customer_id}"}

    # Enrich each order with product_name
    for order in orders:
        pid = order.get("product_id")
        if pid:
            prod_resp = dynamodb.get_item(
                TableName=PRODUCTS_TABLE,
                Key={"product_id": {"S": pid}},
            )
            prod_item = prod_resp.get("Item")
            if prod_item:
                product = deserialize_item(prod_item)
                order["product_name"] = product.get("product_name", "Unknown")

    return {"orders": orders}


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


def list_products(event: dict) -> dict:
    """List all products, optionally filtered by product_category."""
    category = event.get("category")

    scan_params: dict = {"TableName": PRODUCTS_TABLE}

    # Apply category filter if provided
    if category:
        scan_params["FilterExpression"] = "product_category = :cat"
        scan_params["ExpressionAttributeValues"] = {":cat": {"S": category}}

    products = []
    while True:
        response = dynamodb.scan(**scan_params)
        products.extend(deserialize_item(item) for item in response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not products:
        return {"message": f"No products found{' for category: ' + category if category else ''}."}

    return {"products": products, "count": len(products)}


def search_users_by_name(event: dict) -> dict:
    """Find customers by name (case-insensitive contains match)."""
    name = event.get("name")
    if not name:
        return {"error": "name is required"}

    scan_params = {
        "TableName": CUSTOMERS_TABLE,
        "FilterExpression": "contains(#n, :name)",
        "ExpressionAttributeNames": {"#n": "name"},
        "ExpressionAttributeValues": {":name": {"S": name}},
    }

    customers = []
    while True:
        response = dynamodb.scan(**scan_params)
        customers.extend(deserialize_item(item) for item in response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not customers:
        return {"message": f"No customers found matching name: {name}"}

    return {"customers": customers, "count": len(customers)}


def get_orders_by_status(event: dict) -> dict:
    """Filter orders by status (e.g. DELIVERED, SHIPPED, RETURNED, REFUNDED)."""
    status = event.get("status")
    if not status:
        return {"error": "status is required"}

    scan_params = {
        "TableName": ORDERS_TABLE,
        "FilterExpression": "#s = :status",
        "ExpressionAttributeNames": {"#s": "status"},
        "ExpressionAttributeValues": {":status": {"S": status.upper()}},
    }

    orders = []
    while True:
        response = dynamodb.scan(**scan_params)
        orders.extend(deserialize_item(item) for item in response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not orders:
        return {"message": f"No orders found with status: {status.upper()}"}

    return {"orders": orders, "count": len(orders)}


def get_latest_refunded_order(event: dict) -> dict:
    """Get the most recent order with REFUNDED status."""
    scan_params = {
        "TableName": ORDERS_TABLE,
        "FilterExpression": "#s = :status",
        "ExpressionAttributeNames": {"#s": "status"},
        "ExpressionAttributeValues": {":status": {"S": "REFUNDED"}},
    }

    refunded_orders = []
    while True:
        response = dynamodb.scan(**scan_params)
        refunded_orders.extend(deserialize_item(item) for item in response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not refunded_orders:
        return {"message": "No refunded orders found."}

    # Sort by purchased_date descending, return the most recent
    refunded_orders.sort(key=lambda x: x.get("purchased_date", ""), reverse=True)
    latest = refunded_orders[0]

    # Enrich with product name
    product_id = latest.get("product_id")
    if product_id:
        product_response = dynamodb.get_item(
            TableName=PRODUCTS_TABLE,
            Key={"product_id": {"S": product_id}},
        )
        product_item = product_response.get("Item")
        if product_item:
            product = deserialize_item(product_item)
            latest["product_name"] = product.get("product_name", "Unknown")

    return {"latest_refunded_order": latest}


def find_returned_products(event: dict) -> dict:
    """Find all orders with status RETURNED, enriched with product names."""
    # Scan the orders table for items with status "RETURNED"
    scan_params = {
        "TableName": ORDERS_TABLE,
        "FilterExpression": "#s = :status",
        "ExpressionAttributeNames": {"#s": "status"},
        "ExpressionAttributeValues": {":status": {"S": "RETURNED"}},
    }

    returned_orders = []
    while True:
        response = dynamodb.scan(**scan_params)
        returned_orders.extend(
            deserialize_item(item) for item in response.get("Items", [])
        )
        # Handle pagination
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not returned_orders:
        return {"message": "No returned orders found."}

    # Enrich each order with product name from workshop-products table
    for order in returned_orders:
        product_id = order.get("product_id")
        if product_id:
            product_response = dynamodb.get_item(
                TableName=PRODUCTS_TABLE,
                Key={"product_id": {"S": product_id}},
            )
            product_item = product_response.get("Item")
            if product_item:
                product = deserialize_item(product_item)
                order["product_name"] = product.get("product_name", "Unknown")
            else:
                order["product_name"] = "Unknown"

    return {"returned_orders": returned_orders, "count": len(returned_orders)}


def check_stock_and_alternatives(event: dict) -> dict:
    """Check if a product is in stock. If zero inventory, return 2-3 alternatives in the same category."""
    product_id = event.get("product_id")
    if not product_id:
        return {"error": "product_id is required"}

    # Look up the requested product
    response = dynamodb.get_item(
        TableName=PRODUCTS_TABLE,
        Key={"product_id": {"S": product_id}},
    )
    item = response.get("Item")
    if not item:
        return {"error": f"No product found with ID: {product_id}"}

    product = deserialize_item(item)
    inventory = int(product.get("inventory", 0))

    if inventory > 0:
        return {"product": product, "in_stock": True, "inventory": inventory}

    # Out of stock — find alternatives in the same category
    category = product.get("product_category", "")
    alt_params = {
        "TableName": PRODUCTS_TABLE,
        "FilterExpression": "product_category = :cat AND product_id <> :pid AND inventory > :zero",
        "ExpressionAttributeValues": {
            ":cat": {"S": category},
            ":pid": {"S": product_id},
            ":zero": {"N": "0"},
        },
    }

    alternatives = []
    while True:
        alt_response = dynamodb.scan(**alt_params)
        alternatives.extend(deserialize_item(i) for i in alt_response.get("Items", []))
        if "LastEvaluatedKey" not in alt_response or len(alternatives) >= 3:
            break
        alt_params["ExclusiveStartKey"] = alt_response["LastEvaluatedKey"]

    return {
        "product": product,
        "in_stock": False,
        "inventory": 0,
        "alternatives": alternatives[:3],
    }


def get_customer_spend_tier(event: dict) -> dict:
    """Calculate a customer's spend tier based on total order amounts."""
    customer_id = event.get("customer_id")
    if not customer_id:
        return {"error": "customer_id is required"}

    # Query all orders for the customer
    response = dynamodb.query(
        TableName=ORDERS_TABLE,
        KeyConditionExpression="customer_id = :cid",
        ExpressionAttributeValues={":cid": {"S": customer_id}},
    )
    orders = [deserialize_item(item) for item in response.get("Items", [])]

    if not orders:
        return {"error": f"No orders found for customer {customer_id}"}

    # Sum up total spend from order amounts
    total_spend = sum(float(order.get("amount", 0)) for order in orders)

    # Determine tier based on total spend
    if total_spend >= 10000:
        tier = "Platinum"
    elif total_spend >= 5000:
        tier = "Gold"
    elif total_spend >= 1000:
        tier = "Silver"
    else:
        tier = "Bronze"

    return {
        "customer_id": customer_id,
        "total_spend": round(total_spend, 2),
        "tier": tier,
        "order_count": len(orders),
    }


def list_customers(event: dict) -> dict:
    """List all customers in the database."""
    scan_params: dict = {"TableName": CUSTOMERS_TABLE}

    customers = []
    while True:
        response = dynamodb.scan(**scan_params)
        customers.extend(deserialize_item(item) for item in response.get("Items", []))
        if "LastEvaluatedKey" not in response:
            break
        scan_params["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not customers:
        return {"message": "No customers found."}

    return {"customers": customers, "count": len(customers)}


def generate_return_label(event: dict) -> dict:
    """Generate a return shipping label for an order."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")

    if not customer_id or not product_id:
        return {"error": "customer_id and product_id are required"}

    # Verify the order exists
    response = dynamodb.get_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
    )
    item = response.get("Item")
    if not item:
        return {"error": f"No order found for customer {customer_id} and product {product_id}"}

    order = deserialize_item(item)

    # Generate a unique return label ID
    label_id = f"RTN-{uuid.uuid4().hex[:8].upper()}"
    return {
        "return_label_id": label_id,
        "customer_id": customer_id,
        "product_id": product_id,
        "status": order.get("status"),
        "instructions": "Print this label and attach it to the outside of the package. Drop off at any authorized courier.",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def create_order(event: dict) -> dict:
    """Create a new order for a customer."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")

    if not customer_id or not product_id:
        return {"error": "customer_id and product_id are required"}

    # Verify customer exists
    cust_response = dynamodb.get_item(
        TableName=CUSTOMERS_TABLE,
        Key={"customer_id": {"S": customer_id}},
    )
    if not cust_response.get("Item"):
        return {"error": f"Customer {customer_id} not found"}

    # Verify product exists and get price
    prod_response = dynamodb.get_item(
        TableName=PRODUCTS_TABLE,
        Key={"product_id": {"S": product_id}},
    )
    if not prod_response.get("Item"):
        return {"error": f"Product {product_id} not found"}

    product = deserialize_item(prod_response["Item"])
    price = product.get("price", 0)

    # Create the order
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dynamodb.put_item(
        TableName=ORDERS_TABLE,
        Item={
            "customer_id": {"S": customer_id},
            "product_id": {"S": product_id},
            "status": {"S": "ORDERED"},
            "purchased_date": {"S": today},
            "amount": {"N": str(price)},
        },
    )

    return {
        "message": "Order created successfully",
        "customer_id": customer_id,
        "product_id": product_id,
        "product_name": product.get("product_name", "Unknown"),
        "amount": price,
        "status": "ORDERED",
        "purchased_date": today,
    }


def cancel_order(event: dict) -> dict:
    """Cancel an order by updating its status to CANCELLED."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")

    if not customer_id or not product_id:
        return {"error": "customer_id and product_id are required"}

    # Verify order exists
    response = dynamodb.get_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
    )
    if not response.get("Item"):
        return {"error": f"No order found for customer {customer_id} and product {product_id}"}

    order = deserialize_item(response["Item"])
    current_status = order.get("status", "")

    # Only allow cancellation for orders not yet delivered/returned/refunded
    if current_status in ("DELIVERED", "RETURNED", "REFUNDED", "CANCELLED"):
        return {"error": f"Cannot cancel order with status: {current_status}"}

    dynamodb.update_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
        UpdateExpression="SET #s = :status",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":status": {"S": "CANCELLED"}},
    )

    return {
        "message": "Order cancelled successfully",
        "customer_id": customer_id,
        "product_id": product_id,
        "previous_status": current_status,
        "new_status": "CANCELLED",
    }


def process_refund(event: dict) -> dict:
    """Mark an order as REFUNDED and calculate the refund amount."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")
    reason = event.get("reason", "Customer request")

    if not customer_id or not product_id:
        return {"error": "customer_id and product_id are required"}

    # Get the order
    response = dynamodb.get_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
    )
    if not response.get("Item"):
        return {"error": f"No order found for customer {customer_id} and product {product_id}"}

    order = deserialize_item(response["Item"])
    current_status = order.get("status", "")

    # Only allow refund for delivered or returned orders
    if current_status not in ("DELIVERED", "RETURNED", "OPENED"):
        return {"error": f"Cannot refund order with status: {current_status}. Must be DELIVERED, RETURNED, or OPENED."}

    amount = float(order.get("amount", 0))

    # Update status to REFUNDED
    dynamodb.update_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
        UpdateExpression="SET #s = :status",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":status": {"S": "REFUNDED"}},
    )

    return {
        "message": "Refund processed successfully",
        "customer_id": customer_id,
        "product_id": product_id,
        "refund_amount": amount,
        "reason": reason,
        "previous_status": current_status,
        "new_status": "REFUNDED",
    }


def update_order_status(event: dict) -> dict:
    """Update an order's status to a new value."""
    customer_id = event.get("customer_id")
    product_id = event.get("product_id")
    new_status = event.get("new_status")

    if not customer_id or not product_id or not new_status:
        return {"error": "customer_id, product_id, and new_status are required"}

    valid_statuses = {"ORDERED", "SHIPPED", "DELIVERED", "OPENED", "RETURNED", "REFUNDED", "CANCELLED"}
    new_status = new_status.upper()
    if new_status not in valid_statuses:
        return {"error": f"Invalid status: {new_status}. Valid: {', '.join(sorted(valid_statuses))}"}

    # Verify order exists
    response = dynamodb.get_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
    )
    if not response.get("Item"):
        return {"error": f"No order found for customer {customer_id} and product {product_id}"}

    order = deserialize_item(response["Item"])
    previous_status = order.get("status", "")

    dynamodb.update_item(
        TableName=ORDERS_TABLE,
        Key={"customer_id": {"S": customer_id}, "product_id": {"S": product_id}},
        UpdateExpression="SET #s = :status",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":status": {"S": new_status}},
    )

    return {
        "message": f"Order status updated from {previous_status} to {new_status}",
        "customer_id": customer_id,
        "product_id": product_id,
        "previous_status": previous_status,
        "new_status": new_status,
    }


def create_product(event: dict) -> dict:
    """Add a new product to the catalog. Auto-generates a product_id if not provided."""
    product_name = event.get("product_name")
    product_category = event.get("product_category")
    provider = event.get("provider", "")
    price = event.get("price")
    inventory = event.get("inventory", 0)

    if not product_name or not product_category or price is None:
        return {"error": "product_name, product_category, and price are required"}

    # Auto-generate product_id: scan for highest existing P-XXX and increment
    scan_response = dynamodb.scan(
        TableName=PRODUCTS_TABLE,
        ProjectionExpression="product_id",
    )
    existing_ids = [item["product_id"]["S"] for item in scan_response.get("Items", [])]

    # Extract numeric portions and find the max
    max_num = 0
    for pid in existing_ids:
        match = re.match(r"P-(\d+)", pid)
        if match:
            max_num = max(max_num, int(match.group(1)))

    product_id = f"P-{max_num + 1:03d}"

    # Write the new product
    dynamodb.put_item(
        TableName=PRODUCTS_TABLE,
        Item={
            "product_id": {"S": product_id},
            "product_name": {"S": product_name},
            "product_category": {"S": product_category},
            "provider": {"S": provider},
            "price": {"N": str(price)},
            "inventory": {"N": str(int(inventory))},
        },
    )

    return {
        "message": "Product created successfully",
        "product_id": product_id,
        "product_name": product_name,
        "product_category": product_category,
        "provider": provider,
        "price": price,
        "inventory": int(inventory),
    }


# Map tool names to handler functions
TOOL_HANDLERS = {
    "order_lookup": order_lookup,
    "user_lookup": user_lookup,
    "product_lookup": product_lookup,
    "list_products": list_products,
    "search_users_by_name": search_users_by_name,
    "get_orders_by_status": get_orders_by_status,
    "get_latest_refunded_order": get_latest_refunded_order,
    "find_returned_products": find_returned_products,
    "check_stock_and_alternatives": check_stock_and_alternatives,
    "get_customer_spend_tier": get_customer_spend_tier,
    "generate_return_label": generate_return_label,
    "create_order": create_order,
    "cancel_order": cancel_order,
    "process_refund": process_refund,
    "update_order_status": update_order_status,
    "list_customers": list_customers,
    "create_product": create_product,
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
