"""
Sanatan Drishti - the conversational agent (POST /chat).

This is the CHAT path. The structured one-shot report path lives in
report_service.py and is used by POST /api/report.

What changed, and why
---------------------
The graph used to be built once at import: the model client, the tool
list and the prompt were all frozen the moment the module loaded. That
had two consequences worth removing.

    * Importing this module with no API key raised, so the whole site
      failed to start over a missing credential.

    * Changing anything - the provider, the model name, the system
      prompt - meant a restart.

Now the graph is built on demand and cached against a revision counter
that the admin panel bumps on every change. Switch the agent from
Gemini to a local llama in the panel and the very next message uses it.
Nothing here needs editing to add a provider.

The tool list is assembled the same way: the birth-chart tool is always
present, and every enabled HTTP integration becomes an additional tool
described by the text the admin typed. That is how the agent gains a
capability without a code change.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Dict, List

from langchain_core.tools import StructuredTool, tool
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
)

from langgraph.graph import StateGraph, START, MessagesState
from langgraph.prebuilt import ToolNode, tools_condition

import astro_service
import integrations
import llm_provider
import report_builder


logger = logging.getLogger("sanatan_drishti.agent")


class AgentUnavailable(RuntimeError):
    """No model is configured, so the agent cannot answer at all."""


# ======================================================================
# 1. THE ASTROLOGY TOOL - always present
# ======================================================================

@tool
def calculate_birth_chart(
    name: str,
    date_of_birth: str,
    birth_time: str,
    birth_place: str,
) -> str:
    """Calculate a sidereal (Lahiri) birth chart with the Sanatan Drishti
    astronomy engine.

    Use this for any question that needs planetary positions, the
    ascendant, houses, nakshatras, aspects, dasha periods or numerology.

    Args:
        name: Full name of the person.
        date_of_birth: Date of birth, DD-MM-YYYY (YYYY-MM-DD also accepted).
        birth_time: Time of birth, e.g. "3:10 PM" or "15:10".
        birth_place: City and country, e.g. "Lucknow, India".

    Returns:
        A text block of calculated chart facts. Every number in it is
        computed; never alter these values.
    """

    try:

        chart = astro_service.compute_chart(
            name,
            date_of_birth,
            birth_time,
            birth_place,
        )

    except astro_service.ChartError as error:

        return json.dumps({
            "status": "invalid_input",
            "message": str(error),
        })

    except Exception as error:          # engine / network / ephemeris
        return json.dumps({
            "status": "engine_error",
            "error_type": type(error).__name__,
            "message": str(error),
        })

    return (
        "STATUS: ok\n"
        "These values are CALCULATED. Reproduce them exactly; never "
        "invent or adjust an astronomical value.\n\n"
        + report_builder.build_facts_block(chart)
    )


# ======================================================================
# 2. TOOLS BUILT FROM THE ADMIN PANEL
# ======================================================================

_TOOL_NAME = re.compile(r"[^a-zA-Z0-9_-]")


def _safe_tool_name(raw: str, fallback: str) -> str:
    """
    Model APIs accept only [a-zA-Z0-9_-] in a tool name, and reject the
    whole request otherwise - so one stray space typed in the panel
    would break every chat message. Clean it here instead.
    """

    cleaned = _TOOL_NAME.sub("_", (raw or "").strip())[:60].strip("_")

    return cleaned or _TOOL_NAME.sub("_", fallback)[:60]


def _endpoint_tool(resolved) -> StructuredTool:
    """Wrap one configured HTTP service as a tool the model can call."""

    name = _safe_tool_name(resolved.get("tool_name"), resolved.key)

    description = (
        resolved.get("description")
        or f"Call the {resolved.label} service."
    )

    def _call(query: str) -> str:
        try:
            return integrations.call_endpoint(resolved, query)
        except Exception as error:
            logger.warning("endpoint tool %s failed: %s", name, error)
            return json.dumps({
                "status": "endpoint_error",
                "service": resolved.label,
                "message": str(error)[:300],
            })

    _call.__doc__ = description

    return StructuredTool.from_function(
        func=_call,
        name=name,
        description=description,
    )


def build_tools() -> List[Any]:
    """The chart tool, plus one per enabled HTTP integration."""

    tools: List[Any] = [calculate_birth_chart]

    seen = {"calculate_birth_chart"}

    try:
        endpoints = integrations.all_resolved(category="endpoint")
    except Exception as error:
        logger.error("could not load endpoint integrations: %s", error)
        return tools

    for resolved in endpoints:

        if not integrations.is_usable(resolved):
            continue

        try:
            built = _endpoint_tool(resolved)
        except Exception as error:
            logger.error("integration %s is not a usable tool: %s",
                         resolved.key, error)
            continue

        if built.name in seen:
            logger.warning("two integrations claim the tool name %s",
                           built.name)
            continue

        seen.add(built.name)
        tools.append(built)

    return tools


# ======================================================================
# 3. THE GRAPH, REBUILT WHEN CONFIGURATION CHANGES
# ======================================================================

_lock = threading.Lock()

_cache: Dict[str, Any] = {"revision": None, "graph": None, "meta": {}}


def _compile(revision: str) -> Dict[str, Any]:

    chosen = integrations.active_llm()

    if chosen is None:
        raise AgentUnavailable(
            "No language model is configured. Open the admin panel, add "
            "a provider under Integrations, and activate it - or set "
            "GEMINI_API_KEY in the environment."
        )

    tools = build_tools()

    prompt = integrations.system_prompt()

    def call_model(state: MessagesState):
        messages = [SystemMessage(content=prompt)] + state["messages"]

        # Walk the same busy/missing/permanent fallback chain the report
        # path already uses (llm_provider.invoke_active), instead of a
        # single model frozen at compile time. A stale or overloaded
        # model name no longer breaks every chat message - it is simply
        # skipped in favour of the next one in the chain.
        response, _model_name = llm_provider.invoke_active(
            messages, tools=tools
        )
        return {"messages": [response]}

    builder = StateGraph(MessagesState)

    builder.add_node("model", call_model)

    if tools:
        builder.add_node("tools", ToolNode(tools))
        builder.add_edge(START, "model")
        builder.add_conditional_edges("model", tools_condition)
        builder.add_edge("tools", "model")
    else:
        builder.add_edge(START, "model")

    described = llm_provider.describe_active()

    return {
        "revision": revision,
        "graph": builder.compile(),
        "meta": {
            "provider": described.get("provider"),
            "model": described.get("model"),
            "tools": [getattr(t, "name", str(t)) for t in tools],
        },
    }


def get_graph():
    """The compiled graph for the current configuration."""

    try:
        revision = integrations.revision()
    except Exception:
        revision = "0"

    with _lock:

        if _cache["graph"] is None or _cache["revision"] != revision:
            _cache.update(_compile(revision))
            logger.info("agent rebuilt: %s", _cache["meta"])

        return _cache["graph"]


def describe() -> Dict[str, Any]:
    """What the panel and /api/health show about the agent."""

    described = llm_provider.describe_active()

    try:
        tools = [getattr(t, "name", str(t)) for t in build_tools()]
    except Exception:
        tools = []

    return {
        "ready": described.get("configured", False),
        "provider": described.get("provider"),
        "provider_label": described.get("label"),
        "model": described.get("model"),
        "source": described.get("source"),
        "tools": tools,
        "prompt_overridden": bool(
            integrations.store.get_setting(integrations.SYSTEM_PROMPT, "").strip()
        ),
    }


def reset() -> None:
    """Drop the cached graph so the next message rebuilds it."""

    with _lock:
        _cache["graph"] = None
        _cache["revision"] = None


# ======================================================================
# 4. RUNNING ONE TURN
# ======================================================================

def _as_text(content: Any) -> str:
    """Flatten whatever shape a provider returns into plain text."""

    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("text"):
                    parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)

    return str(content or "")


def run(message: str, history: List[Dict[str, str]] | None = None) -> str:
    """
    One conversational turn.

    `history` is an optional list of {"role": "user"|"assistant",
    "content": ...} so a session can keep context across messages.
    """

    graph = get_graph()

    messages: List[Any] = []

    for turn in history or []:
        role = (turn.get("role") or "").lower()
        content = turn.get("content") or ""
        if not content:
            continue
        if role in ("assistant", "ai"):
            messages.append(AIMessage(content=content))
        else:
            messages.append(HumanMessage(content=content))

    messages.append(HumanMessage(content=message))

    result = graph.invoke({"messages": messages})

    return _as_text(result["messages"][-1].content)


# Kept so anything importing `graph` still works. It is a property-like
# lookup rather than a module-level build, so importing this module
# never needs a configured provider.
def __getattr__(name: str):
    if name == "graph":
        return get_graph()
    if name == "SYSTEM_PROMPT":
        import agent_prompt
        return agent_prompt.SYSTEM_PROMPT
    raise AttributeError(name)


# ======================================================================
# 5. TERMINAL TEST
# ======================================================================

if __name__ == "__main__":

    import config

    print()
    print("=" * 52)
    print("       SANATAN DRISHTI AI AGENT")
    print("=" * 52)
    print()

    state = describe()

    if not state["ready"]:
        print("No model is configured.")
        print("Set GEMINI_API_KEY in .env, or add a provider in the")
        print("admin panel at http://localhost:8000/admin")
        print()
        raise SystemExit(1)

    print(f"Provider : {state['provider_label']} ({state['source']})")
    print(f"Model    : {state['model']}")
    print(f"Tools    : {', '.join(state['tools'])}")
    print()
    print("Type 'exit' to end the conversation.")
    print()

    conversation: List[Dict[str, str]] = []

    while True:

        user_input = input("You: ")

        if user_input.lower().strip() in ("exit", "quit"):
            print("Goodbye.")
            break

        try:
            answer = run(user_input, conversation)
        except Exception as error:
            print(f"\n[{type(error).__name__}] {error}\n")
            continue

        conversation.append({"role": "user", "content": user_input})
        conversation.append({"role": "assistant", "content": answer})

        print()
        print("Sanatan Drishti:")
        print()
        print(answer)
        print()
