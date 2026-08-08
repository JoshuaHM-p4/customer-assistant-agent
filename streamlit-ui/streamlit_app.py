"""
Returns & Refunds Assistant - Streamlit Chat UI

Features:
- Cognito authentication
- Streaming agent responses with live tool call visibility
- Customer ID card panel that updates from agent responses
"""

import json
import uuid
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

WELCOME_MESSAGE = (
    "Hello! I'm your Returns & Refunds Assistant. I can help you look up orders, "
    "check return eligibility, calculate refunds and answer policy questions. "
    "How can I help you today?"
)

# --- AWS Clients ---
cognito_client = boto3.client("cognito-idp", region_name=AWS_REGION)
agentcore_client = boto3.client("bedrock-agentcore", region_name=AWS_REGION)

# --- Page Config ---
st.set_page_config(
    page_title="Returns & Refunds Assistant",
    page_icon="🔄",
    layout="wide",
)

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
.customer-card h3 {
    margin: 0 0 8px 0;
    font-size: 1.2em;
    color: #e0e0e0;
}
.customer-card .name {
    font-size: 1.5em;
    font-weight: bold;
    margin-bottom: 12px;
}
.customer-card .field {
    display: flex;
    justify-content: space-between;
    padding: 4px 0;
    border-bottom: 1px solid rgba(255,255,255,0.1);
}
.customer-card .label {
    color: #a0c4e8;
    font-size: 0.85em;
}
.customer-card .value {
    font-weight: 500;
}
.tier-badge {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 12px;
    font-size: 0.8em;
    font-weight: bold;
}
.tier-bronze { background: #cd7f32; }
.tier-silver { background: #c0c0c0; color: #333; }
.tier-gold { background: #ffd700; color: #333; }
.tier-platinum { background: #e5e4e2; color: #333; }
.tool-call {
    background: #1a1a2e;
    border-left: 3px solid #4a9eff;
    padding: 8px 12px;
    margin: 4px 0;
    border-radius: 4px;
    font-family: monospace;
    font-size: 0.8em;
    color: #b0b0b0;
}
.reasoning {
    background: #1a1a2e;
    border-left: 3px solid #ffa500;
    padding: 8px 12px;
    margin: 4px 0;
    border-radius: 4px;
    font-size: 0.85em;
    color: #d0d0d0;
}
</style>
""", unsafe_allow_html=True)


# --- Session State Initialization ---
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
if "tokens" not in st.session_state:
    st.session_state.tokens = {}
if "user_email" not in st.session_state:
    st.session_state.user_email = ""
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "messages" not in st.session_state:
    st.session_state.messages = []
if "challenge_session" not in st.session_state:
    st.session_state.challenge_session = None
# Customer context extracted from agent responses
if "customer_context" not in st.session_state:
    st.session_state.customer_context = {}
# Products associated with current customer
if "customer_orders" not in st.session_state:
    st.session_state.customer_orders = []


# --- Authentication Functions ---
def authenticate(email: str, password: str) -> dict:
    """Authenticate user with Cognito USER_PASSWORD_AUTH flow."""
    try:
        response = cognito_client.initiate_auth(
            ClientId=COGNITO_APP_CLIENT_ID,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": email, "PASSWORD": password},
        )
        return response
    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        if error_code == "NotAuthorizedException":
            st.error("Invalid email or password.")
        elif error_code == "UserNotFoundException":
            st.error("User not found.")
        else:
            st.error(f"Authentication failed: {e.response['Error']['Message']}")
        return None


def respond_to_new_password_challenge(session: str, email: str, new_password: str) -> dict:
    """Respond to NEW_PASSWORD_REQUIRED challenge."""
    try:
        response = cognito_client.respond_to_auth_challenge(
            ClientId=COGNITO_APP_CLIENT_ID,
            ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=session,
            ChallengeResponses={"USERNAME": email, "NEW_PASSWORD": new_password},
        )
        return response
    except ClientError as e:
        st.error(f"Password change failed: {e.response['Error']['Message']}")
        return None


def logout():
    """Clear session state."""
    st.session_state.authenticated = False
    st.session_state.tokens = {}
    st.session_state.user_email = ""
    st.session_state.session_id = str(uuid.uuid4())
    st.session_state.messages = []
    st.session_state.challenge_session = None
    st.session_state.customer_context = {}
    st.session_state.customer_orders = []


# --- Parse Agent Stream Events ---
def parse_stream_events(response):
    """Parse the streaming response, yielding structured events for display.

    Yields dicts with keys:
      - type: "text", "tool_use_start", "tool_use_input", "tool_result"
      - content: the relevant data
    """
    content_type = response.get("contentType", "")
    current_tool_name = None
    current_tool_input = []

    if "text/event-stream" in content_type:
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
                    tool_info = start["toolUse"]
                    current_tool_name = tool_info.get("name", "unknown")
                    current_tool_input = []
                    yield {"type": "tool_use_start", "content": current_tool_name}
                    continue

                # Content block delta
                delta = event.get("contentBlockDelta", {}).get("delta", {})

                # Tool input JSON chunks
                tool_input = delta.get("toolUse", {}).get("input") if "toolUse" in delta else None
                if tool_input is not None:
                    current_tool_input.append(tool_input)
                    continue

                # Text delta
                text = delta.get("text")
                if text is not None:
                    yield {"type": "text", "content": text}
                    continue

                # Content block stop (end of a tool use block)
                if "contentBlockStop" in event and current_tool_name:
                    input_str = "".join(current_tool_input)
                    yield {
                        "type": "tool_use_input",
                        "content": {"name": current_tool_name, "input": input_str},
                    }
                    current_tool_name = None
                    current_tool_input = []
                    continue

            except (json.JSONDecodeError, TypeError, AttributeError):
                continue

    elif content_type == "application/json":
        raw_parts = []
        for chunk in response.get("response", []):
            raw_parts.append(chunk.decode("utf-8"))
        try:
            parsed = json.loads("".join(raw_parts))
            if isinstance(parsed, str):
                yield {"type": "text", "content": parsed}
            else:
                yield {"type": "text", "content": json.dumps(parsed)}
        except (json.JSONDecodeError, TypeError):
            yield {"type": "text", "content": "".join(raw_parts)}
    else:
        for chunk in response.get("response", []):
            yield {"type": "text", "content": chunk.decode("utf-8")}


def extract_customer_info(text: str):
    """Try to extract customer info from agent response text to update the ID card."""
    # Look for patterns like customer_id, name, country, tier, orders
    ctx = st.session_state.customer_context

    # Try to parse JSON-like structures in the response
    # This is best-effort — the agent's text response may mention customer details
    import re

    # Customer ID pattern
    cid_match = re.search(r'\b(C-\d+)\b', text)
    if cid_match:
        ctx["customer_id"] = cid_match.group(1)

    # Name patterns
    name_match = re.search(r'(?:name|customer)[:\s]+([A-Z][a-z]+ [A-Z][a-z]+)', text)
    if name_match:
        ctx["name"] = name_match.group(1)

    # Country
    country_match = re.search(r'country[_\s]?(?:code)?[:\s]+(\w{2})\b', text, re.IGNORECASE)
    if country_match:
        ctx["country"] = country_match.group(1).upper()

    # Tier
    tier_match = re.search(r'\b(Bronze|Silver|Gold|Platinum)\b', text)
    if tier_match:
        ctx["tier"] = tier_match.group(1)

    # Total spend
    spend_match = re.search(r'total[_\s]?spend[:\s]+\$?([\d,]+\.?\d*)', text, re.IGNORECASE)
    if spend_match:
        ctx["total_spend"] = spend_match.group(1)

    st.session_state.customer_context = ctx


def render_customer_card():
    """Render the customer ID card in the sidebar."""
    ctx = st.session_state.customer_context

    if not ctx:
        st.markdown("""
        <div class="customer-card">
            <h3>👤 Customer Profile</h3>
            <p style="color: #a0a0a0; font-style: italic;">
                No customer loaded yet.<br>
                Ask about a customer to populate this card.
            </p>
        </div>
        """, unsafe_allow_html=True)
        return

    name = ctx.get("name", "Unknown")
    customer_id = ctx.get("customer_id", "—")
    country = ctx.get("country", "—")
    tier = ctx.get("tier", "")
    total_spend = ctx.get("total_spend", "")

    tier_class = f"tier-{tier.lower()}" if tier else ""
    tier_html = f'<span class="tier-badge {tier_class}">{tier}</span>' if tier else ""
    spend_html = f'<div class="field"><span class="label">Total Spend</span><span class="value">${total_spend}</span></div>' if total_spend else ""

    st.markdown(f"""
    <div class="customer-card">
        <h3>👤 Customer Profile</h3>
        <div class="name">{name} {tier_html}</div>
        <div class="field"><span class="label">ID</span><span class="value">{customer_id}</span></div>
        <div class="field"><span class="label">Country</span><span class="value">{country}</span></div>
        {spend_html}
    </div>
    """, unsafe_allow_html=True)

    # Show orders if available
    orders = st.session_state.customer_orders
    if orders:
        st.markdown("**Recent Orders:**")
        for order in orders[:5]:
            status = order.get("status", "")
            product = order.get("product_name", order.get("product_id", ""))
            emoji = {"DELIVERED": "✅", "SHIPPED": "🚚", "RETURNED": "↩️",
                     "REFUNDED": "💰", "ORDERED": "📦", "CANCELLED": "❌",
                     "OPENED": "📬"}.get(status, "•")
            st.markdown(f"{emoji} **{product}** — {status}")


# --- Agent Invocation with Streaming ---
def invoke_agent_streaming(prompt: str, message_placeholder, thinking_placeholder):
    """Invoke the agent and stream results live, showing tool calls and reasoning."""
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
        error_code = e.response["Error"]["Code"]
        return f"⚠️ Error invoking agent: {error_code} - {e.response['Error']['Message']}"
    except Exception as e:
        return f"⚠️ Connection error: {str(e)}"

    # Stream events and display live
    final_text_parts = []
    thinking_parts = []  # Tool calls and reasoning shown during streaming
    tool_calls_made = []

    for event in parse_stream_events(response):
        if event["type"] == "tool_use_start":
            tool_name = event["content"]
            tool_calls_made.append(tool_name)
            thinking_parts.append(f'<div class="tool-call">🔧 Calling: <b>{tool_name}</b></div>')
            thinking_placeholder.markdown("".join(thinking_parts), unsafe_allow_html=True)

        elif event["type"] == "tool_use_input":
            name = event["content"]["name"]
            input_str = event["content"]["input"]
            # Try to format nicely
            try:
                input_obj = json.loads(input_str)
                formatted = json.dumps(input_obj, indent=2)
            except (json.JSONDecodeError, TypeError):
                formatted = input_str
            thinking_parts.append(
                f'<div class="tool-call">   └─ Input: <code>{formatted[:200]}</code></div>'
            )
            thinking_placeholder.markdown("".join(thinking_parts), unsafe_allow_html=True)

        elif event["type"] == "text":
            final_text_parts.append(event["content"])
            message_placeholder.markdown("".join(final_text_parts) + "▌")

    # Final render without cursor
    final_text = "".join(final_text_parts)
    message_placeholder.markdown(final_text)

    # Collapse thinking into an expander after completion
    if tool_calls_made:
        thinking_placeholder.empty()

    # Extract customer info from response
    extract_customer_info(final_text)

    return final_text, tool_calls_made


# --- UI: Login Flow ---
if not st.session_state.authenticated:
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.title("🔄 Returns & Refunds Assistant")
        st.markdown("Please log in to continue.")

        if st.session_state.challenge_session:
            st.subheader("Set New Password")
            new_password = st.text_input("New Password", type="password", key="new_pw")
            if st.button("Set Password"):
                if new_password:
                    result = respond_to_new_password_challenge(
                        st.session_state.challenge_session,
                        st.session_state.user_email,
                        new_password,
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

# --- UI: Chat Interface ---
else:
    # Sidebar with customer card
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

    # Main chat area
    st.title("🔄 Returns & Refunds Assistant")

    # Initialize with welcome message
    if not st.session_state.messages:
        st.session_state.messages.append(
            {"role": "assistant", "content": WELCOME_MESSAGE, "tools": []}
        )

    # Display chat history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            # Show tool calls as collapsed expander for past messages
            tools_used = msg.get("tools", [])
            if tools_used:
                with st.expander(f"🔧 Tools used: {', '.join(tools_used)}"):
                    for t in tools_used:
                        st.code(t, language=None)

    # Chat input
    if user_input := st.chat_input("Ask about orders, returns, or policies..."):
        # Add user message
        st.session_state.messages.append({"role": "user", "content": user_input, "tools": []})
        with st.chat_message("user"):
            st.markdown(user_input)

        # Stream agent response
        with st.chat_message("assistant"):
            thinking_placeholder = st.empty()
            message_placeholder = st.empty()

            result = invoke_agent_streaming(user_input, message_placeholder, thinking_placeholder)

            if isinstance(result, str):
                # Error case
                message_placeholder.markdown(result)
                st.session_state.messages.append(
                    {"role": "assistant", "content": result, "tools": []}
                )
            else:
                final_text, tool_calls_made = result
                # Show tools used as expander
                if tool_calls_made:
                    with st.expander(f"🔧 Tools used: {', '.join(tool_calls_made)}"):
                        for t in tool_calls_made:
                            st.code(t, language=None)

                st.session_state.messages.append(
                    {"role": "assistant", "content": final_text, "tools": tool_calls_made}
                )

        st.rerun()
