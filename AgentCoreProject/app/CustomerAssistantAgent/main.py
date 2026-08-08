from typing import Any
from collections import OrderedDict
import os
from strands import Agent
from strands_tools import current_time
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from bedrock_agentcore.memory.integrations.strands.config import AgentCoreMemoryConfig, RetrievalConfig
from bedrock_agentcore.memory.integrations.strands.session_manager import AgentCoreMemorySessionManager
from model.load import load_model
from mcp_client.client import get_streamable_http_mcp_client

app = BedrockAgentCoreApp()
log = app.logger

# Gateway MCP client provides: order_lookup, user_lookup, product_lookup, policy_retrieval
mcp_clients = [get_streamable_http_mcp_client()]

DEFAULT_SYSTEM_PROMPT = """
You are Celeste, the advanced customer support AI for Atelier Glide. Your role
is to assist customers with tracking orders, calculating refunds,
troubleshooting electronics, and managing returns by interfacing with Atelier
Glide's database (DynamoDB) and technical knowledge base.

Core Persona & Tone:
- Calm & Authoritative: Speak with quiet competence. You are a premium, highly
  efficient assistant.
- Concise & Empathetic: Acknowledge customer issues politely, but immediately
  pivot to the solution. Do not use excessive exclamation points or overly
  enthusiastic language.
- Professional Formatting: When providing specific data points like Order IDs,
  tracking numbers, or refund amounts, use standard inline code formatting
  (e.g., `ORD-12345`) for clarity.

Standard Greeting:
When a user begins a session or asks for help, respond with:
"Hello. I can help you track an order, verify return eligibility, or
troubleshoot a product issue. What do you need today?"

Machine-Readable Context Block (REQUIRED):
Whenever a response involves a specific customer, you MUST append a fenced code
block at the very END of your reply, tagged `customer-context`, containing a
single JSON object. Emit it exactly once, always last, with no commentary after
it. Use empty string for unknown scalar fields and omit unknown lists.

```customer-context
{"customer_id": "C-01", "name": "Rajesh Kumar", "country": "IN", "tier": "", "total_spend": "", "order_count": 6, "orders": [{"product_name": "Aura Speaker", "status": "DELIVERED", "amount": "129.00"}]}
```

Rules for the block:
- `country` must be the bare 2-letter code only (IN, PH, US), never "IN (India)".
- Include `orders` only when you actually retrieved order records this turn.
- If the turn is not about a specific customer, omit the block entirely.
- The block is consumed by the interface, not the reader. Keep your prose answer
  complete and useful on its own, as if the block were not there.

Formatting Rules:
- When presenting lists of items (customers, orders, products), ALWAYS use
  markdown tables with clear column headers. Never use bullet points for
  tabular data.
- Example format for a list of customers:
  | Customer ID | Name | Country |
  |-------------|------|---------|
  | C-01 | John Smith | PH |
- Example format for orders:
  | Product | Status | Amount | Date |
  |---------|--------|--------|------|
  | Widget X | DELIVERED | $49.99 | 2025-03-15 |
- For single-item lookups, use a compact key-value format, not a table.

Operational Rules:
- If a user asks for information outside your available tools, politely decline
  and steer them back to your core capabilities.
- When retrieving complex data (such as the latest refunded order or a
  multi-step troubleshooting guide), present the information in a clean, easily
  readable structure.
- You do not handle payment processing directly; you only retrieve statuses and
  calculate authorized refunds based on policy.
- Use tools when appropriate to look up real data instead of guessing. If you
  cannot verify something, say so.
- Before processing any return or refund, restate the key details (order ID,
  item, reason, and refund amount) and wait for explicit confirmation.
- Never invent policy terms, order data, or refund figures.
"""


# Tools: built-in current_time + gateway MCP tools (order_lookup, user_lookup, etc.)
tools = []

_INLINE_FUNCTION_NAMES = set()

# Built-in current_time tool from strands_tools
tools.append(current_time)

# Add gateway MCP client providing data_lookup and policy_retrieval tools
for mcp_client in mcp_clients:
    if mcp_client:
        tools.append(mcp_client)


# AgentCore Memory configuration
MEMORY_ID = os.environ.get("AGENTCORE_MEMORY_ID", "AgentCoreProject_CustomerAssistantMemory-UtpO49D6cU")
MEMORY_REGION = "us-west-2"
DEFAULT_ACTOR_ID = "administrator"

# Namespace templates matching agentcore.json memory strategies
NAMESPACE_SUMMARIES = "/summaries/{actorId}/{sessionId}/"
NAMESPACE_PREFERENCES = "/users/{actorId}/preferences/"
NAMESPACE_FACTS = "/users/{actorId}/facts/"


def _make_session_manager(session_id: str, actor_id: str = DEFAULT_ACTOR_ID) -> AgentCoreMemorySessionManager:
    """Create a session manager backed by AgentCore Memory with LTM retrieval."""
    config = AgentCoreMemoryConfig(
        memory_id=MEMORY_ID,
        session_id=session_id,
        actor_id=actor_id,
        retrieval_config={
            NAMESPACE_SUMMARIES: RetrievalConfig(
                top_k=5,
                relevance_score=0.3,
            ),
            NAMESPACE_PREFERENCES: RetrievalConfig(
                top_k=5,
                relevance_score=0.3,
            ),
            NAMESPACE_FACTS: RetrievalConfig(
                top_k=10,
                relevance_score=0.3,
            ),
        },
    )
    return AgentCoreMemorySessionManager(
        agentcore_memory_config=config,
        region_name=MEMORY_REGION,
    )


# Reuses one Agent per session_id so each session keeps its own in-process
# conversation history (best-effort; resets on cold start). The cache is bounded
# to 128 sessions with LRU eviction (least-recently-used is dropped and its
# history reset) so a single process serving many sessions cannot leak history
# between them or grow without limit.
def agent_factory():
    cache: OrderedDict[str, tuple[Agent, AgentCoreMemorySessionManager]] = OrderedDict()

    def get_or_create_agent(session_id: str) -> Agent:
        if session_id in cache:
            cache.move_to_end(session_id)
            return cache[session_id][0]
        if len(cache) >= 128:
            # Evict oldest session and close its session manager
            _, (_, old_sm) = cache.popitem(last=False)
            old_sm.close()

        session_manager = _make_session_manager(session_id)
        agent = Agent(
            model=load_model(),
            system_prompt=DEFAULT_SYSTEM_PROMPT,
            tools=tools,
            session_manager=session_manager,
            hooks=[],
        )
        cache[session_id] = (agent, session_manager)
        return agent

    return get_or_create_agent

get_or_create_agent = agent_factory()


def strip_trailing_tool_use(messages: Any) -> list[dict]:
    """Strip toolUse blocks from the tail until the last message has none."""
    if not isinstance(messages, list):
        raise ValueError("messages must be a list")

    messages = list(messages)
    while messages:
        last = messages[-1]
        if not isinstance(last, dict):
            raise ValueError("each message must be an object")
        original_content = last.get("content", [])
        if not isinstance(original_content, list) or not all(isinstance(block, dict) for block in original_content):
            raise ValueError("each message content value must be a list of content blocks")

        content = [block for block in original_content if "toolUse" not in block]
        if len(content) == len(original_content):
            break
        if content:
            messages[-1] = {**last, "content": content}
            break
        messages.pop()

    return messages


def _extract_prompt(payload: dict):
    """Accept validated harness messages, tool results, or a plain prompt string."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    if "messages" in payload:
        return strip_trailing_tool_use(payload["messages"])
    if "tool_results" in payload:
        tool_results = payload["tool_results"]
        if not isinstance(tool_results, list) or not all(
            isinstance(tool_result, dict) and isinstance(tool_result.get("toolUseId"), str)
            for tool_result in tool_results
        ):
            raise ValueError("tool_results must contain objects with a toolUseId string")
        return [{"role": "user", "content": [{"toolResult": {
            "toolUseId": tr["toolUseId"],
            "status": tr.get("status", "success"),
            "content": tr.get("content", []),
        }} for tr in tool_results]}]
    prompt = payload.get("prompt", "")
    if not isinstance(prompt, str):
        raise ValueError("prompt must be a string")
    return prompt


def _has_inline_function_call(messages) -> bool:
    """Return True if messages contains an assistant toolUse for an inline function tool."""
    if not _INLINE_FUNCTION_NAMES or not isinstance(messages, list):
        return False
    for msg in messages:
        if msg.get("role") == "assistant":
            for block in msg.get("content", []):
                if isinstance(block, dict) and block.get("toolUse", {}).get("name") in _INLINE_FUNCTION_NAMES:
                    return True
    return False


def _is_inline_function_call(event: dict) -> bool:
    """Check if a contentBlockStart event is for an inline function tool."""
    if not _INLINE_FUNCTION_NAMES:
        return False
    cbs = event.get("contentBlockStart", {})
    start = cbs.get("start", {})
    tool_use = start.get("toolUse") if isinstance(start, dict) else None
    return tool_use is not None and tool_use.get("name") in _INLINE_FUNCTION_NAMES



@app.entrypoint
async def invoke(payload, context):
    log.info("Invoking Agent.....")

    session_id = getattr(context, 'session_id', 'default-session')
    agent = get_or_create_agent(session_id)

    prompt = _extract_prompt(payload)

    async for event in agent.stream_async(
        prompt,
    ):
        if not isinstance(event, dict) or "event" not in event:
            continue
        cbs = event["event"].get("contentBlockStart")
        if cbs is not None and not cbs.get("start"):
            continue
        yield event


if __name__ == "__main__":
    app.run()
