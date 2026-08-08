"""
Returns & Refunds Assistant - Streamlit Chat UI

Authenticates via Cognito USER_PASSWORD_AUTH, then invokes the AgentCore Runtime
agent with streaming responses.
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
st.set_page_config(page_title="Returns & Refunds Assistant", page_icon="🔄")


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


# --- Authentication Functions ---
def authenticate(email: str, password: str) -> dict:
    """Authenticate user with Cognito USER_PASSWORD_AUTH flow."""
    try:
        response = cognito_client.initiate_auth(
            ClientId=COGNITO_APP_CLIENT_ID,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={
                "USERNAME": email,
                "PASSWORD": password,
            },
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
            ChallengeResponses={
                "USERNAME": email,
                "NEW_PASSWORD": new_password,
            },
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


# --- Agent Invocation ---
def invoke_agent(prompt: str) -> str:
    """Invoke the AgentCore Runtime agent and return the streamed response."""
    # Derive actor_id from email (part before @)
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

    # Process streaming response — extract text from contentBlockDelta events
    content_type = response.get("contentType", "")
    content_parts = []

    if "text/event-stream" in content_type:
        for line in response["response"].iter_lines(chunk_size=10):
            if line:
                decoded = line.decode("utf-8")
                if decoded.startswith("data: "):
                    decoded = decoded[6:]
                # Try to parse the event JSON and extract text deltas
                try:
                    event_data = json.loads(decoded)
                    # Handle nested {"event": {...}} wrapper
                    event = event_data.get("event", event_data)
                    # Extract text from contentBlockDelta
                    delta = event.get("contentBlockDelta", {}).get("delta", {})
                    text = delta.get("text")
                    if text is not None:
                        content_parts.append(text)
                except (json.JSONDecodeError, TypeError, AttributeError):
                    # Not JSON or unexpected structure — skip non-text events
                    pass
    elif content_type == "application/json":
        raw_parts = []
        for chunk in response.get("response", []):
            raw_parts.append(chunk.decode("utf-8"))
        try:
            parsed = json.loads("".join(raw_parts))
            if isinstance(parsed, str):
                content_parts.append(parsed)
            else:
                content_parts.append(json.dumps(parsed))
        except (json.JSONDecodeError, TypeError):
            content_parts.append("".join(raw_parts))
    else:
        for chunk in response.get("response", []):
            content_parts.append(chunk.decode("utf-8"))

    return "".join(content_parts) if content_parts else "No response from agent."


# --- UI: Login Flow ---
if not st.session_state.authenticated:
    st.title("🔄 Returns & Refunds Assistant")
    st.markdown("Please log in to continue.")

    # Handle NEW_PASSWORD_REQUIRED challenge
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
        # Login form with workshop defaults for convenience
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
    st.title("🔄 Returns & Refunds Assistant")

    # Sidebar
    with st.sidebar:
        st.markdown(f"**User:** {st.session_state.user_email}")
        st.markdown(f"**Session:** `{st.session_state.session_id[:8]}...`")
        if st.button("Logout"):
            logout()
            st.rerun()

    # Initialize with welcome message
    if not st.session_state.messages:
        st.session_state.messages.append(
            {"role": "assistant", "content": WELCOME_MESSAGE}
        )

    # Display chat history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    # Chat input
    if user_input := st.chat_input("Ask about orders, returns, or policies..."):
        # Add user message
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        # Get agent response
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                response = invoke_agent(user_input)
            st.markdown(response)

        # Store assistant response
        st.session_state.messages.append({"role": "assistant", "content": response})
