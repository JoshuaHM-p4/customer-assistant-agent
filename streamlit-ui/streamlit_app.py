"""
Celeste - Atelier Glide Customer Support

Chat interface for the Celeste AI agent. Streams responses from
AgentCore, renders structured tool results as data cards, and
maintains a customer profile panel in the sidebar.
"""

import json
import re
import uuid
from pathlib import Path
from collections import Counter
import streamlit as st
import boto3
from botocore.exceptions import ClientError

# Resolve paths relative to this script (works regardless of cwd)
SCRIPT_DIR = Path(__file__).parent
LOGO_WITH_TEXT = str(SCRIPT_DIR / "static" / "logo-with-text.png")
LOGO_ONLY = str(SCRIPT_DIR / "static" / "logo-only.png")

# --- Configuration ---
AWS_REGION = "us-west-2"
COGNITO_USER_POOL_ID = "us-west-2_Y0VDpNG27"
COGNITO_APP_CLIENT_ID = "4oavbq4fgm8te34vtn6fdl8tv"
AGENT_RUNTIME_ARN = (
    "arn:aws:bedrock-agentcore:us-west-2:881209948337:runtime/"
    "AgentCoreProject_CustomerAssistantAgent-dBO3IgD3X4"
)

# Theme colors (matching config.toml)
COLOR_PRIMARY = "#bb5a38"
COLOR_BG = "#f4f3ed"
COLOR_BG_SECONDARY = "#ecebe3"
COLOR_TEXT = "#3d3a2a"
COLOR_BORDER = "#d3d2ca"

# --- AWS Clients ---
cognito_client = boto3.client("cognito-idp", region_name=AWS_REGION)
agentcore_client = boto3.client("bedrock-agentcore", region_name=AWS_REGION)

# --- Page Config ---
st.set_page_config(
    page_title="Celeste | Atelier Glide",
    page_icon=LOGO_ONLY,
    layout="wide",
)

# --- Custom CSS: editorial minimalism ---
st.markdown(f"""
<style>
/* Customer profile card in sidebar */
.customer-card {{
    background: {COLOR_BG_SECONDARY};
    border: 1px solid {COLOR_BORDER};
    border-radius: 0.6rem;
    padding: 16px;
    color: {COLOR_TEXT};
    margin-bottom: 12px;
}}
.customer-card h3 {{
    margin: 0 0 8px 0;
    font-size: 0.9em;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: {COLOR_PRIMARY};
}}
.customer-card .name {{
    font-size: 1.3em;
    font-weight: 600;
    margin-bottom: 10px;
}}
.customer-card .field {{
    display: flex;
    justify-content: space-between;
    padding: 4px 0;
    border-bottom: 1px solid {COLOR_BORDER};
    font-size: 0.9em;
}}
.customer-card .label {{ color: #7a7668; }}
.customer-card .value {{ font-weight: 500; }}
.tier-badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 10px;
    font-size: 0.7em;
    font-weight: bold;
    margin-left: 6px;
    text-transform: uppercase;
}}
.tier-bronze {{ background: #cd7f32; color: white; }}
.tier-silver {{ background: #c0c0c0; color: #333; }}
.tier-gold {{ background: #ffd700; color: #333; }}
.tier-platinum {{ background: #e5e4e2; color: #333; }}

/* Chat message styling */
div[data-testid="stChatMessage"]:has(div[data-testid="chatAvatarIcon-assistant"]),
div[data-testid="stChatMessage"]:has(img) {{
    background: {COLOR_BG_SECONDARY};
    border-radius: 0.6rem;
    padding: 12px 16px;
    margin-bottom: 4px;
}}
div[data-testid="stChatMessage"]:has(div[data-testid="chatAvatarIcon-user"]) {{
    background: transparent;
}}
/* Hide user avatar icon entirely */
div[data-testid="chatAvatarIcon-user"] {{
    display: none;
}}

/* Data card for structured tool results */
.data-card {{
    background: {COLOR_BG_SECONDARY};
    border: 1px solid {COLOR_BORDER};
    border-left: 3px solid {COLOR_PRIMARY};
    border-radius: 0.4rem;
    padding: 14px 16px;
    margin: 8px 0;
    font-size: 0.9em;
}}
.data-card .card-title {{
    font-size: 0.8em;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: {COLOR_PRIMARY};
    margin-bottom: 8px;
    font-weight: 600;
}}
.data-card .card-row {{
    display: flex;
    justify-content: space-between;
    padding: 3px 0;
    border-bottom: 1px solid {COLOR_BORDER};
}}
.data-card .card-row:last-child {{ border-bottom: none; }}
.data-card .card-label {{ color: #7a7668; }}
.data-card .card-value {{ font-weight: 500; }}

/* Brand header */
.brand-subtitle {{
    font-size: 0.85em;
    color: #7a7668;
    margin-top: -10px;
    margin-bottom: 20px;
}}
</style>
""", unsafe_allow_html=True)


# --- Session State ---
defaults = {
    "authenticated": False,
    "tokens": {},
    "user_email": "",
    "session_id": str(uuid.uuid4()),
    "messages": [],
    "challenge_session": None,
    "customer_context": {},
    "customer_orders": [],
    "customer_history": [],      # Stack of previous customer contexts
    "customer_history_idx": -1,  # Current position in history (-1 = latest/live)
}
for key, val in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = val


# --- Auth Functions ---
def authenticate(email: str, password: str) -> dict:
    """Authenticate against Cognito user pool."""
    try:
        return cognito_client.initiate_auth(
            ClientId=COGNITO_APP_CLIENT_ID,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": email, "PASSWORD": password},
        )
    except ClientError as e:
        code = e.response["Error"]["Code"]
        if code == "NotAuthorizedException":
            st.error("Invalid email or password.")
        elif code == "UserNotFoundException":
            st.error("User not found.")
        else:
            st.error(f"Auth failed: {e.response['Error']['Message']}")
        return None


def respond_to_new_password_challenge(session, email, new_password):
    """Handle Cognito NEW_PASSWORD_REQUIRED challenge."""
    try:
        return cognito_client.respond_to_auth_challenge(
            ClientId=COGNITO_APP_CLIENT_ID,
            ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=session,
            ChallengeResponses={"USERNAME": email, "NEW_PASSWORD": new_password},
        )
    except ClientError as e:
        st.error(f"Password change failed: {e.response['Error']['Message']}")
        return None


def logout():
    """Reset all session state to logged-out defaults."""
    for key, val in defaults.items():
        st.session_state[key] = val
    st.session_state["session_id"] = str(uuid.uuid4())


# --- Tool Name Formatting ---
def clean_tool_name(raw_name: str) -> str:
    """Strip gateway prefix. 'data-lookup___order_lookup' -> 'order_lookup'"""
    if "___" in raw_name:
        return raw_name.split("___", 1)[1]
    return raw_name


def format_tool_summary(tool_calls: list) -> str:
    """Deduplicated tool call summary for display."""
    cleaned = [clean_tool_name(t) for t in tool_calls]
    counts = Counter(cleaned)
    parts = []
    for name, count in counts.items():
        parts.append(f"`{name}` x{count}" if count > 1 else f"`{name}`")
    return ", ".join(parts)


# --- Structured Data Card Renderer ---
def render_data_card(title: str, fields: dict):
    """Render a structured data result as a styled card (secondary bg, left accent)."""
    rows = ""
    for label, value in fields.items():
        rows += f'<div class="card-row"><span class="card-label">{label}</span><span class="card-value">{value}</span></div>'
    st.markdown(f"""
    <div class="data-card">
        <div class="card-title">{title}</div>
        {rows}
    </div>
    """, unsafe_allow_html=True)


def render_order_card(order: dict):
    """Render a single order as a data card."""
    fields = {}
    if order.get("customer_id"):
        fields["Customer"] = f'<code>{order["customer_id"]}</code>'
    if order.get("product_name") or order.get("product_id"):
        fields["Product"] = order.get("product_name", order.get("product_id", ""))
    if order.get("product_id") and order.get("product_name"):
        fields["Product ID"] = f'<code>{order["product_id"]}</code>'
    if order.get("status"):
        fields["Status"] = order["status"]
    if order.get("amount"):
        fields["Amount"] = f'${order["amount"]}'
    if order.get("purchased_date"):
        fields["Purchased"] = order["purchased_date"]
    render_data_card("Order", fields)


def render_refund_card(data: dict):
    """Render refund result as a data card."""
    order = data.get("latest_refunded_order", data)
    fields = {}
    if order.get("customer_id"):
        fields["Customer"] = f'<code>{order["customer_id"]}</code>'
    if order.get("product_name") or order.get("product_id"):
        fields["Product"] = order.get("product_name", order.get("product_id", ""))
    if order.get("amount"):
        fields["Refund Amount"] = f'${order["amount"]}'
    if order.get("status"):
        fields["Status"] = order["status"]
    if order.get("purchased_date"):
        fields["Original Purchase"] = order["purchased_date"]
    render_data_card("Refund Record", fields)


def try_render_structured_data(result_text: str) -> bool:
    """
    Attempt to detect and render structured JSON data from the agent response.
    Returns True if structured data was rendered as a card.
    """
    # Look for JSON blocks in the response (agent sometimes wraps data)
    json_match = re.search(r'```json\s*(.*?)\s*```', result_text, re.DOTALL)
    if not json_match:
        return False
    try:
        data = json.loads(json_match.group(1))
    except (json.JSONDecodeError, TypeError):
        return False

    # Render based on structure
    if "latest_refunded_order" in data:
        render_refund_card(data)
        return True
    if "orders" in data and isinstance(data["orders"], list):
        for order in data["orders"][:5]:
            render_order_card(order)
        return True
    if "customer" in data:
        c = data["customer"]
        render_data_card("Customer", {
            "ID": f'<code>{c.get("customer_id", "")}</code>',
            "Name": c.get("name", ""),
            "Country": c.get("country_code", ""),
        })
        return True
    return False


# --- Customer Context Extraction from Tool Results ---
CUSTOMER_CONTEXT_PATTERN = re.compile(
    r"```customer-context\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)


def _extract_customer_context(text: str) -> tuple[str, dict | None]:
    """Remove and parse the agent's machine-readable customer context block."""
    matches = CUSTOMER_CONTEXT_PATTERN.findall(text)
    visible_text = CUSTOMER_CONTEXT_PATTERN.sub("", text).strip()
    if not matches:
        return visible_text, None

    try:
        context = json.loads(matches[-1])
    except (json.JSONDecodeError, TypeError):
        return visible_text, None
    return visible_text, context if isinstance(context, dict) else None


def _apply_customer_context(data: dict) -> None:
    """Apply structured context, replacing stale data when the customer changes."""
    customer_id = str(data.get("customer_id", "")).strip()
    current_id = st.session_state.customer_context.get("customer_id", "")

    # A new customer must not inherit the previous customer's name or country.
    if customer_id and customer_id != current_id:
        st.session_state.customer_context = {}
        st.session_state.customer_orders = []

    ctx = st.session_state.customer_context
    field_map = {
        "customer_id": "customer_id",
        "name": "name",
        "country": "country",
        "tier": "tier",
        "total_spend": "total_spend",
        "order_count": "order_count",
    }
    for source, target in field_map.items():
        value = data.get(source)
        if value not in (None, ""):
            ctx[target] = str(value).strip()

    if ctx.get("country"):
        ctx["country"] = ctx["country"].split()[0].upper()

    orders = data.get("orders")
    if isinstance(orders, list):
        st.session_state.customer_orders = [order for order in orders if isinstance(order, dict)]

    st.session_state.customer_context = ctx


def _update_customer_context_from_text(text: str):
    """
    Extract customer context from the agent's response text.
    Handles markdown tables, inline code mentions, and prose patterns.
    Updates session_state.customer_context and customer_orders.
    """
    ctx = st.session_state.customer_context

    # --- 1. Parse markdown tables for customer/order data ---
    # Match table rows (skip header and separator lines)
    table_rows = re.findall(r'^\|(.+)\|$', text, re.MULTILINE)
    if len(table_rows) >= 3:  # header + separator + at least one data row
        # Parse header to understand columns
        header_cells = [c.strip().lower() for c in table_rows[0].split('|')]
        # Skip separator row (row[1] is usually dashes)
        data_rows = table_rows[2:]

        # Detect if this is a customer table
        has_customer_id_col = any('customer' in h and 'id' in h for h in header_cells)
        has_name_col = any(h == 'name' for h in header_cells)

        # Detect if this is an order table
        has_product_col = any('product' in h for h in header_cells)
        has_status_col = any('status' in h for h in header_cells)

        # If single-customer context (only one data row with customer info)
        if has_customer_id_col and len(data_rows) == 1:
            cells = [c.strip() for c in data_rows[0].split('|')]
            for i, header in enumerate(header_cells):
                if i < len(cells):
                    val = re.sub(r'`([^`]+)`', r'\1', cells[i]).strip()  # strip backticks
                    if 'customer' in header and 'id' in header:
                        ctx["customer_id"] = val
                    elif header == 'name':
                        ctx["name"] = val
                    elif 'country' in header:
                        ctx["country"] = val

        # Parse order tables into customer_orders
        if has_product_col and has_status_col:
            orders = []
            for row in data_rows:
                cells = [re.sub(r'`([^`]+)`', r'\1', c).strip() for c in row.split('|')]
                order = {}
                for i, header in enumerate(header_cells):
                    if i < len(cells):
                        if 'product' in header:
                            order["product_name"] = cells[i]
                        elif 'status' in header:
                            order["status"] = cells[i]
                        elif 'amount' in header or 'price' in header:
                            order["amount"] = cells[i].replace('$', '')
                        elif 'date' in header:
                            order["purchased_date"] = cells[i]
                        elif 'customer' in header and 'id' in header:
                            order["customer_id"] = cells[i]
                if order:
                    orders.append(order)
            if orders:
                st.session_state.customer_orders = orders
                # If all orders are for the same customer, set context
                cids = {o.get("customer_id") for o in orders if o.get("customer_id")}
                if len(cids) == 1:
                    ctx["customer_id"] = cids.pop()

    # --- 2. Inline/prose extraction (fallback for non-table responses) ---
    # Customer ID: matches C-01, C-12, etc. in backticks or plain text
    cid_match = re.search(r'`?(C-\d+)`?', text)
    if cid_match:
        customer_id = cid_match.group(1)
        if customer_id != ctx.get("customer_id"):
            # Reset stale fields before populating the newly referenced customer.
            ctx = {"customer_id": customer_id}
            st.session_state.customer_orders = []
        else:
            ctx["customer_id"] = customer_id

    # Name: handles "- **Name:** X", "Name: X", "**Name**: X", bullet or no bullet
    name_match = re.search(
        r'(?:^|\n)\s*[-*]?\s*\**(?:name|customer\s*name)[:\s*]*\**[:\s]*(.+?)$',
        text, re.IGNORECASE | re.MULTILINE
    )
    if name_match:
        extracted_name = name_match.group(1).strip().strip('*').strip('`').strip()
        if extracted_name and extracted_name != "Unknown":
            ctx["name"] = extracted_name

    # Country: handles "- **Country:** IN (India)", "Country: PH", etc.
    country_match = re.search(
        r'(?:^|\n)\s*[-*]?\s*\**(?:country(?:_code)?)[:\s*]*\**[:\s]*([A-Za-z]{2,3})',
        text, re.IGNORECASE | re.MULTILINE
    )
    if country_match:
        ctx["country"] = country_match.group(1).upper()

    # Tier
    tier_match = re.search(r'\b(Bronze|Silver|Gold|Platinum)\b', text)
    if tier_match:
        ctx["tier"] = tier_match.group(1)

    # Total spend: "$1,234.56" or "total spend: 1234.56"
    spend_match = re.search(r'(?:total.?spend|spend)[:\s]*\$?([\d,]+\.?\d*)', text, re.IGNORECASE)
    if spend_match:
        ctx["total_spend"] = spend_match.group(1).replace(',', '')

    # Order count
    order_count_match = re.search(r'(\d+)\s+orders?\b', text, re.IGNORECASE)
    if order_count_match:
        ctx["order_count"] = order_count_match.group(1)

    st.session_state.customer_context = ctx


def extract_from_tool_result(tool_name: str, result_json: str):
    """Parse tool result JSON to update sidebar customer card context."""
    clean = clean_tool_name(tool_name)
    try:
        data = json.loads(result_json)
    except (json.JSONDecodeError, TypeError):
        return

    ctx = st.session_state.customer_context

    if clean == "user_lookup" and "customer" in data:
        c = data["customer"]
        ctx["customer_id"] = c.get("customer_id", ctx.get("customer_id", ""))
        ctx["name"] = c.get("name", ctx.get("name", ""))
        ctx["country"] = c.get("country_code", ctx.get("country", ""))

    elif clean == "get_customer_spend_tier":
        ctx["customer_id"] = data.get("customer_id", ctx.get("customer_id", ""))
        ctx["tier"] = data.get("tier", "")
        ctx["total_spend"] = str(data.get("total_spend", ""))
        ctx["order_count"] = data.get("order_count", "")

    elif clean == "order_lookup" and "orders" in data:
        st.session_state.customer_orders = data["orders"]
        if data["orders"]:
            ctx["customer_id"] = data["orders"][0].get("customer_id", ctx.get("customer_id", ""))

    elif clean == "list_customers" and "customers" in data:
        ctx["_all_customers"] = data["customers"]
        ctx["_customer_count"] = data.get("count", len(data["customers"]))

    st.session_state.customer_context = ctx


# --- Stream Parser ---
def invoke_agent_streaming(prompt: str, status_container):
    """Invoke AgentCore runtime, stream SSE events, collect text and tool calls."""
    actor_id = st.session_state.user_email.split("@")[0]
    session_id = f"{actor_id}-{st.session_state.session_id}"
    payload = json.dumps({"prompt": prompt}).encode()

    try:
        response = agentcore_client.invoke_agent_runtime(
            agentRuntimeArn=AGENT_RUNTIME_ARN,
            runtimeSessionId=session_id,
            payload=payload,
        )
    except ClientError as e:
        return f"Error: {e.response['Error']['Code']} - {e.response['Error']['Message']}", []
    except Exception as e:
        return f"Connection error: {str(e)}", []

    content_type = response.get("contentType", "")
    final_text_parts = []
    tool_calls = []
    current_tool_name = None
    current_tool_input_parts = []
    tool_log_lines = []

    if "text/event-stream" not in content_type:
        # Non-streaming fallback
        raw = []
        for chunk in response.get("response", []):
            raw.append(chunk.decode("utf-8"))
        text = "".join(raw)
        try:
            parsed = json.loads(text)
            text = parsed if isinstance(parsed, str) else json.dumps(parsed)
        except (json.JSONDecodeError, TypeError):
            pass
        return text, []

    for line in response["response"].iter_lines(chunk_size=10):
        if not line:
            continue
        decoded = line.decode("utf-8")
        if decoded.startswith("data: "):
            decoded = decoded[6:]
        try:
            event_data = json.loads(decoded)
            event = event_data.get("event", event_data)

            # Tool use start
            cbs = event.get("contentBlockStart", {})
            start = cbs.get("start", {})
            if start and "toolUse" in start:
                current_tool_name = start["toolUse"].get("name", "unknown")
                current_tool_input_parts = []
                tool_calls.append(current_tool_name)
                tool_log_lines.append(f"  {clean_tool_name(current_tool_name)}")
                status_container.update(label=f"Calling {clean_tool_name(current_tool_name)}...")
                status_container.code("\n".join(tool_log_lines), language="text")
                continue

            # Content block delta
            delta = event.get("contentBlockDelta", {}).get("delta", {})

            # Tool input accumulation
            if "toolUse" in delta:
                inp = delta["toolUse"].get("input", "")
                if inp:
                    current_tool_input_parts.append(inp)
                continue

            # Text output
            text = delta.get("text")
            if text is not None:
                final_text_parts.append(text)
                continue

            # Content block stop (tool use complete)
            if "contentBlockStop" in event and current_tool_name:
                input_str = "".join(current_tool_input_parts)
                try:
                    formatted = json.dumps(json.loads(input_str), indent=2)
                except (json.JSONDecodeError, TypeError):
                    formatted = input_str
                tool_log_lines.append(f"   input: {formatted[:150]}")
                status_container.code("\n".join(tool_log_lines), language="text")
                current_tool_name = None
                current_tool_input_parts = []
                continue

            if "contentBlockDelta" in event:
                pass

        except (json.JSONDecodeError, TypeError, AttributeError):
            continue

    final_text = "".join(final_text_parts)
    return final_text, tool_calls


# --- Sidebar: Customer Card ---
def render_customer_card():
    """Render the customer profile card with orders table and history navigation."""
    ctx = st.session_state.customer_context
    history = st.session_state.customer_history

    # History navigation (prev/next buttons)
    if history:
        nav_col1, nav_col2, nav_col3 = st.columns([1, 2, 1])
        with nav_col1:
            if st.button("<", key="hist_prev", width="stretch"):
                idx = st.session_state.customer_history_idx
                if idx == -1:
                    idx = len(history) - 1
                elif idx > 0:
                    idx -= 1
                st.session_state.customer_history_idx = idx
                entry = history[idx]
                st.session_state.customer_context = entry.get("context", {})
                st.session_state.customer_orders = entry.get("orders", [])
                st.rerun()
        with nav_col2:
            idx = st.session_state.customer_history_idx
            total = len(history)
            if idx == -1:
                st.caption(f"Current ({total} saved)")
            else:
                st.caption(f"{idx + 1} of {total}")
        with nav_col3:
            if st.button(">", key="hist_next", width="stretch"):
                idx = st.session_state.customer_history_idx
                if idx >= 0 and idx < len(history) - 1:
                    idx += 1
                    st.session_state.customer_history_idx = idx
                    entry = history[idx]
                    st.session_state.customer_context = entry.get("context", {})
                    st.session_state.customer_orders = entry.get("orders", [])
                else:
                    st.session_state.customer_history_idx = -1
                st.rerun()

    if not ctx or not any(k in ctx for k in ["name", "customer_id"]):
        st.markdown(f"""
        <div class="customer-card">
            <h3>Customer Profile</h3>
            <p style="color: #7a7668; font-style: italic; font-size: 0.85em;">
                No customer selected.<br>Look up a customer to load their profile.
            </p>
        </div>
        """, unsafe_allow_html=True)
        return

    name = ctx.get("name", "Unknown")
    cid = ctx.get("customer_id", "-")
    country = ctx.get("country", "")
    tier = ctx.get("tier", "")
    spend = ctx.get("total_spend", "")
    order_count = ctx.get("order_count", "")

    tier_html = f'<span class="tier-badge tier-{tier.lower()}">{tier}</span>' if tier else ""

    # Build rows conditionally
    rows_html = f'<div class="field"><span class="label">ID</span><span class="value">{cid}</span></div>'
    if country and country not in ("-", ""):
        rows_html += f'<div class="field"><span class="label">Country</span><span class="value">{country}</span></div>'
    if spend:
        rows_html += f'<div class="field"><span class="label">Total Spend</span><span class="value">${spend}</span></div>'
    if order_count:
        rows_html += f'<div class="field"><span class="label">Orders</span><span class="value">{order_count}</span></div>'

    st.markdown(f"""
    <div class="customer-card">
        <h3>Customer Profile</h3>
        <div class="name">{name}{tier_html}</div>
        {rows_html}
    </div>
    """, unsafe_allow_html=True)

    # Orders as a table inside the card
    orders = st.session_state.customer_orders
    if orders:
        import pandas as pd
        order_data = []
        for order in orders[:8]:
            order_data.append({
                "Product": order.get("product_name", order.get("product_id", "")),
                "Status": order.get("status", ""),
                "Amount": f"${order['amount']}" if order.get("amount") else "",
            })
        df = pd.DataFrame(order_data)
        st.dataframe(df, width="stretch", hide_index=True, height=min(35 * len(order_data) + 38, 250))


def _push_customer_to_history():
    """Save current customer context to history stack (deduplicates by customer_id)."""
    ctx = st.session_state.customer_context
    if not ctx or not ctx.get("customer_id"):
        return
    history = st.session_state.customer_history
    # Don't duplicate if last entry is the same customer
    if history and history[-1].get("context", {}).get("customer_id") == ctx.get("customer_id"):
        # Update in place with latest data
        history[-1] = {"context": dict(ctx), "orders": list(st.session_state.customer_orders)}
    else:
        history.append({"context": dict(ctx), "orders": list(st.session_state.customer_orders)})
    # Cap history at 20 entries
    if len(history) > 20:
        history.pop(0)
    st.session_state.customer_history = history
    st.session_state.customer_history_idx = -1


# --- Welcome Message (Celeste persona) ---
def get_welcome_message() -> str:
    return (
        "Hello. I'm Celeste, your support assistant for Atelier Glide.\n\n"
        "I can help you track an order, verify return eligibility, "
        "or troubleshoot a product issue. What do you need today?"
    )


# Agent avatar for chat bubbles (served via static)
AGENT_AVATAR = LOGO_ONLY

# ============================================================
# UI: Login Screen
# ============================================================
if not st.session_state.authenticated:
    # Hide default padding/header to fit in viewport
    st.markdown("""
    <style>
        .block-container { padding-top: 2rem !important; padding-bottom: 1rem !important; }
        header { visibility: hidden; }
    </style>
    """, unsafe_allow_html=True)

    col1, col2, col3 = st.columns([1.3, 1.4, 1.3])
    with col2:
        # Centered logo
        st.markdown(
            '<div style="text-align: center; margin-bottom: 4px;">'
            '<img src="app/static/logo-with-text.png" style="width: 180px;" />'
            '</div>'
            '<p style="text-align: center; color: #7a7668; font-size: 0.82em; margin-bottom: 16px;">Customer Support Portal</p>',
            unsafe_allow_html=True,
        )

        if st.session_state.challenge_session:
            new_pw = st.text_input("New Password", type="password", key="new_pw")
            if st.button("Set Password", type="primary", width="stretch") and new_pw:
                result = respond_to_new_password_challenge(
                    st.session_state.challenge_session, st.session_state.user_email, new_pw
                )
                if result and "AuthenticationResult" in result:
                    st.session_state.tokens = result["AuthenticationResult"]
                    st.session_state.authenticated = True
                    st.session_state.challenge_session = None
                    st.rerun()
        else:
            with st.form("login_form"):
                email = st.text_input("Email", value="administrator@example.com")
                password = st.text_input("Password", type="password", value="Workshop1!")
                submitted = st.form_submit_button("Sign In", type="primary", width="stretch")
            if submitted:
                result = authenticate(email, password)
                if result:
                    if result.get("ChallengeName") == "NEW_PASSWORD_REQUIRED":
                        st.session_state.challenge_session = result["Session"]
                        st.session_state.user_email = email
                        st.rerun()
                    elif "AuthenticationResult" in result:
                        st.session_state.tokens = result["AuthenticationResult"]
                        st.session_state.user_email = email
                        st.session_state.authenticated = True
                        st.rerun()

# ============================================================
# UI: Chat Interface
# ============================================================
else:
    # Sidebar
    with st.sidebar:
        st.image(LOGO_WITH_TEXT, width=180)
        st.caption(f"Operator: {st.session_state.user_email}")
        st.caption(f"Session: {st.session_state.session_id[:8]}")
        st.divider()
        render_customer_card()
        st.divider()
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Clear Customer", width="stretch"):
                st.session_state.customer_context = {}
                st.session_state.customer_orders = []
                st.rerun()
        with col_b:
            if st.button("Sign Out", width="stretch"):
                logout()
                st.rerun()

    # Header
    st.title("Celeste")
    st.markdown('<p class="brand-subtitle">Atelier Glide Support</p>', unsafe_allow_html=True)

    # Initialize with Celeste greeting
    if not st.session_state.messages:
        st.session_state.messages.append({
            "role": "assistant",
            "content": get_welcome_message(),
            "tools": [],
        })

    # Render chat history
    for msg in st.session_state.messages:
        avatar = AGENT_AVATAR if msg["role"] == "assistant" else None
        with st.chat_message(msg["role"], avatar=avatar):
            st.markdown(msg["content"])
            tools_used = msg.get("tools", [])
            if tools_used:
                with st.expander(f"Tools used: {format_tool_summary(tools_used)}"):
                    cleaned = [clean_tool_name(t) for t in tools_used]
                    counts = Counter(cleaned)
                    for name, count in counts.items():
                        label = f"{name} x{count}" if count > 1 else name
                        st.code(label, language=None)

    # Chat input
    if user_input := st.chat_input("Ask about an order, return, or product issue..."):
        st.session_state.messages.append({"role": "user", "content": user_input, "tools": []})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant", avatar=AGENT_AVATAR):
            # Status indicator while tools execute
            with st.status("Working...", expanded=False) as status_container:
                result, tool_calls = invoke_agent_streaming(user_input, status_container)
                if tool_calls:
                    status_container.update(
                        label=f"Done ({format_tool_summary(tool_calls)})",
                        state="complete",
                        expanded=False,
                    )
                else:
                    status_container.update(label="Done", state="complete", expanded=False)

            visible_result, customer_data = _extract_customer_context(result)
            if customer_data:
                _apply_customer_context(customer_data)
            elif visible_result:
                # Fallback for older runtime responses without the context block.
                _update_customer_context_from_text(visible_result)

            if st.session_state.customer_context.get("customer_id"):
                _push_customer_to_history()

            # Render and store only user-facing text, not the hidden context block.
            st.markdown(visible_result)
            try_render_structured_data(visible_result)

            st.session_state.messages.append({
                "role": "assistant",
                "content": visible_result,
                "tools": tool_calls,
            })

        st.rerun()
