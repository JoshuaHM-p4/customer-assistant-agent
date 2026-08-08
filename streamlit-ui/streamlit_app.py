"""
Returns & Refunds Assistant - Streamlit Chat UI

Features:
- Cognito authentication
- Streaming agent responses with collapsible tool call visibility
- Customer ID card panel that updates from tool results
- Deduped tool call display
"""

import json
import re
import uuid
from collections import Counter
import streamlit as st
import boto3
from botocore.exceptions import ClientError

# --- Configuration ---
AWS_REGION = "us-west-2"
COGNITO_USER_POOL_ID = "us-west-2_Y0VDpNG27"
COGNITO_APP_CLIENT_ID = "4oavbq4fgm8te34vtn6fdl8tv"
AGENT_RUNTIME_ARN = (
    "arn:aws:bedrock-agentcore:us-west-2:881209948337:runtime/"
    "AgentCoreProject_CustomerAssistantAgent-dBO3IgD3X4"
)

# --- AWS Clients ---
cognito_client = boto3.client("cognito-idp", region_name=AWS_REGION)
agentcore_client = boto3.client("bedrock-agentcore", region_name=AWS_REGION)

# --- Page Config ---
st.set_page_config(page_title="Returns & Refunds Assistant", page_icon="🔄", layout="wide")

# --- Custom CSS ---
st.markdown("""
<style>
.customer-card {
    background: linear-gradient(135deg, #1e3a5f, #2d5a87);
    border-radius: 12px;
    padding: 20px;
    color: white;
    margin-bottom: 16px;
    box-shadow: 0 4px 6px rgba(0,0,0,0.3);
}
.customer-card h3 { margin: 0 0 8px 0; font-size: 1.1em; color: #a0c4e8; }
.customer-card .name { font-size: 1.4em; font-weight: bold; margin-bottom: 12px; }
.customer-card .field {
    display: flex; justify-content: space-between;
    padding: 4px 0; border-bottom: 1px solid rgba(255,255,255,0.1);
}
.customer-card .label { color: #a0c4e8; font-size: 0.85em; }
.customer-card .value { font-weight: 500; }
.tier-badge {
    display: inline-block; padding: 2px 10px; border-radius: 12px;
    font-size: 0.75em; font-weight: bold; margin-left: 8px;
}
.tier-bronze { background: #cd7f32; }
.tier-silver { background: #c0c0c0; color: #333; }
.tier-gold { background: #ffd700; color: #333; }
.tier-platinum { background: #e5e4e2; color: #333; }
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
}
for key, val in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = val


# --- Auth Functions ---
def authenticate(email: str, password: str) -> dict:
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
    for key, val in defaults.items():
        st.session_state[key] = val
    st.session_state["session_id"] = str(uuid.uuid4())


# --- Tool Name Formatting ---
def clean_tool_name(raw_name: str) -> str:
    """Strip gateway prefix from tool name. 'data-lookup___order_lookup' -> 'order_lookup'"""
    if "___" in raw_name:
        return raw_name.split("___", 1)[1]
    return raw_name


def format_tool_summary(tool_calls: list) -> str:
    """Deduplicate and format tool calls. e.g. 'product_lookup ×3, order_lookup ×1'"""
    cleaned = [clean_tool_name(t) for t in tool_calls]
    counts = Counter(cleaned)
    parts = []
    for name, count in counts.items():
        if count > 1:
            parts.append(f"`{name}` ×{count}")
        else:
            parts.append(f"`{name}`")
    return ", ".join(parts)


# --- Customer Context Extraction from Tool Results ---
def extract_from_tool_result(tool_name: str, result_json: str):
    """Parse tool result JSON to update customer ID card context."""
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
    """Invoke agent, stream events, show tool calls in status container."""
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
        return f"⚠️ Error: {e.response['Error']['Code']} - {e.response['Error']['Message']}", []
    except Exception as e:
        return f"⚠️ Connection error: {str(e)}", []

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
                tool_log_lines.append(f"🔧 {clean_tool_name(current_tool_name)}")
                status_container.update(label=f"🔧 Calling {clean_tool_name(current_tool_name)}...")
                status_container.code("\n".join(tool_log_lines), language="text")
                continue

            # Content block delta
            delta = event.get("contentBlockDelta", {}).get("delta", {})

            # Tool input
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

            # Content block stop — tool use complete
            if "contentBlockStop" in event and current_tool_name:
                input_str = "".join(current_tool_input_parts)
                try:
                    formatted = json.dumps(json.loads(input_str), indent=2)
                except (json.JSONDecodeError, TypeError):
                    formatted = input_str
                tool_log_lines.append(f"   └─ input: {formatted[:150]}")
                status_container.code("\n".join(tool_log_lines), language="text")
                current_tool_name = None
                current_tool_input_parts = []
                continue

            # Tool result (from the model processing tool output)
            # Look for toolResult in user messages being fed back
            if "contentBlockDelta" in event:
                pass  # already handled above

        except (json.JSONDecodeError, TypeError, AttributeError):
            continue

    final_text = "".join(final_text_parts)
    return final_text, tool_calls


# --- Customer Card Renderer ---
def render_customer_card():
    ctx = st.session_state.customer_context
    if not ctx or not any(k in ctx for k in ["name", "customer_id"]):
        st.markdown("""
        <div class="customer-card">
            <h3>👤 Customer Profile</h3>
            <p style="color: #a0a0a0; font-style: italic;">
                No customer loaded.<br>Ask about a customer to see their profile.
            </p>
        </div>
        """, unsafe_allow_html=True)
        return

    name = ctx.get("name", "Unknown")
    cid = ctx.get("customer_id", "—")
    country = ctx.get("country", "—")
    tier = ctx.get("tier", "")
    spend = ctx.get("total_spend", "")

    tier_html = f'<span class="tier-badge tier-{tier.lower()}">{tier}</span>' if tier else ""
    spend_row = f'<div class="field"><span class="label">Total Spend</span><span class="value">${spend}</span></div>' if spend else ""
    order_count = ctx.get("order_count", "")
    orders_row = f'<div class="field"><span class="label">Orders</span><span class="value">{order_count}</span></div>' if order_count else ""

    st.markdown(f"""
    <div class="customer-card">
        <h3>👤 Customer Profile</h3>
        <div class="name">{name}{tier_html}</div>
        <div class="field"><span class="label">ID</span><span class="value">{cid}</span></div>
        <div class="field"><span class="label">Country</span><span class="value">{country}</span></div>
        {spend_row}
        {orders_row}
    </div>
    """, unsafe_allow_html=True)

    # Show orders
    orders = st.session_state.customer_orders
    if orders:
        st.markdown("**Orders:**")
        for order in orders[:8]:
            status = order.get("status", "")
            product = order.get("product_name", order.get("product_id", ""))
            emoji = {"DELIVERED": "✅", "SHIPPED": "🚚", "RETURNED": "↩️",
                     "REFUNDED": "💰", "ORDERED": "📦", "CANCELLED": "❌",
                     "OPENED": "📬"}.get(status, "•")
            st.markdown(f"{emoji} **{product}** — {status}")


# --- Welcome Message ---
def get_welcome_message() -> str:
    user = st.session_state.user_email.split("@")[0].replace(".", " ").title()
    return (
        f"Welcome back, **{user}**! I'm your Returns & Refunds Assistant.\n\n"
        "I can help you with:\n"
        "- Looking up customers and their orders\n"
        "- Checking return eligibility and processing refunds\n"
        "- Answering policy questions\n"
        "- Troubleshooting product issues\n\n"
        "Try asking: *\"List our customers\"* or *\"What did customer C-01 buy?\"*"
    )


# --- UI: Login ---
if not st.session_state.authenticated:
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.title("🔄 Returns & Refunds Assistant")
        st.markdown("Please log in to continue.")

        if st.session_state.challenge_session:
            new_pw = st.text_input("New Password", type="password", key="new_pw")
            if st.button("Set Password") and new_pw:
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
                submitted = st.form_submit_button("Login")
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

# --- UI: Chat ---
else:
    # Sidebar
    with st.sidebar:
        st.markdown(f"**Operator:** {st.session_state.user_email}")
        st.markdown(f"**Session:** `{st.session_state.session_id[:8]}...`")
        st.divider()
        render_customer_card()
        st.divider()
        if st.button("🔄 Clear Customer"):
            st.session_state.customer_context = {}
            st.session_state.customer_orders = []
            st.rerun()
        if st.button("🚪 Logout"):
            logout()
            st.rerun()

    # Main area
    st.title("🔄 Returns & Refunds Assistant")

    # Init welcome message
    if not st.session_state.messages:
        st.session_state.messages.append({
            "role": "assistant",
            "content": get_welcome_message(),
            "tools": [],
        })

    # Render history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            tools_used = msg.get("tools", [])
            if tools_used:
                with st.expander(f"🔧 {format_tool_summary(tools_used)}"):
                    cleaned = [clean_tool_name(t) for t in tools_used]
                    counts = Counter(cleaned)
                    for name, count in counts.items():
                        label = f"{name} ×{count}" if count > 1 else name
                        st.code(label, language=None)

    # Chat input
    if user_input := st.chat_input("Ask about orders, returns, or policies..."):
        st.session_state.messages.append({"role": "user", "content": user_input, "tools": []})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            # Collapsible status for tool calls
            with st.status("🤔 Thinking...", expanded=False) as status_container:
                result, tool_calls = invoke_agent_streaming(user_input, status_container)
                if tool_calls:
                    status_container.update(
                        label=f"✅ Done — {format_tool_summary(tool_calls)}",
                        state="complete",
                        expanded=False,
                    )
                else:
                    status_container.update(label="✅ Done", state="complete", expanded=False)

            # Render final text
            st.markdown(result)

            # Update customer card from text (fallback regex)
            if result:
                # Try regex extraction from visible text
                cid_match = re.search(r'\b(C-\d+)\b', result)
                if cid_match:
                    st.session_state.customer_context.setdefault("customer_id", cid_match.group(1))
                name_match = re.search(r'(?:name|customer)[:\s]+([A-Z][a-z]+ [A-Z][a-z]+)', result)
                if name_match:
                    st.session_state.customer_context["name"] = name_match.group(1)
                tier_match = re.search(r'\b(Bronze|Silver|Gold|Platinum)\b', result)
                if tier_match:
                    st.session_state.customer_context["tier"] = tier_match.group(1)

            st.session_state.messages.append({
                "role": "assistant",
                "content": result,
                "tools": tool_calls,
            })

        st.rerun()
