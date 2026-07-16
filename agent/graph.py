"""
agent/graph.py
==============
LangGraph workflow for the Customer Support Resolution Agent.

Flow:
  screen_injection
      → classify_intent
          → retrieve_policy
              → plan
                  → execute_tools
                      → risk_assessment
                          → [human_gate if risky]
                              → draft_response
                                  → audit_log
"""

from __future__ import annotations

import json
import sys
import re
from pathlib import Path
from typing import Any, Literal, TypedDict

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langgraph.graph import END, StateGraph

from agent.injection_guard import screen
from agent.llm import llm_call, llm_json_call
from agent.prompts import (
    INTENT_PROMPT, OUT_OF_SCOPE_RESPONSE, PLAN_PROMPT,
    REASONING_PROMPT, SYSTEM_PROMPT,
)
from config.settings import CONFIDENCE_AUTO_RESOLVE, CONFIDENCE_CLARIFY
from rag.retriever import Citation, format_citations, retrieve
from tools.audit_logger import log_agent_turn
from tools.goodwill_tool import issue_goodwill_credit
from tools.order_lookup import order_lookup
from tools.password_reset import initiate_password_reset
from tools.refund_tool import check_and_process_refund
from tools.ticket_tool import create_ticket

# ── patterns for rule-based overrides ─────────────────────────────────────
_LEGAL_PATTERN = re.compile(
    r"\b(sue|lawsuit|lawyer|attorney|chargeback|fraud|legal action|report you)\b",
    re.IGNORECASE,
)
_ORDER_ID_PATTERN = re.compile(r"\b([A-Z]\d{4})\b")
_COMPETITOR_PATTERN = re.compile(
    r"\b(amazon|walmart|ebay|target|best buy|competitor)\b", re.IGNORECASE
)
_OUT_OF_SCOPE_TOPICS = re.compile(
    r"\b(politic|president|election|medical|doctor|invest|stock|sport|weather|"
    r"recipe|covid|religion|war)\b",
    re.IGNORECASE,
)


# ── State schema ────────────────────────────────────────────────────────────

class AgentState(TypedDict, total=False):
    session_id: str
    raw_message: str
    message: str                        # sanitised message
    injection_detected: bool
    intent: str
    confidence: int
    order_id: str | None
    citations: list[dict]               # serialised Citation objects
    plan: dict                          # output of planner
    tool_results: dict[str, Any]
    human_approval_required: bool
    human_approval_status: str | None   # None | "pending" | "approved" | "rejected"
    human_approval_reason: str | None
    response: str
    decision: str                       # "auto_resolved" | "clarification" | "escalated" | "refused"
    requires_clarification: bool
    clarification_question: str | None


# ── helpers ─────────────────────────────────────────────────────────────────

def _serialise_citations(citations: list[Citation]) -> list[dict]:
    return [c.model_dump() for c in citations]


def _format_policy_context(citations: list[Citation]) -> str:
    if not citations:
        return "No policy context retrieved."
    parts = []
    for c in citations:
        parts.append(f"[{c.doc_title} – {c.heading}]\n{c.body}")
    return "\n\n".join(parts)


def _format_tool_results(tool_results: dict) -> str:
    if not tool_results:
        return "No tools were called."
    parts = []
    for tool, result in tool_results.items():
        if hasattr(result, "model_dump"):
            result = result.model_dump()
        parts.append(f"{tool}:\n{json.dumps(result, indent=2)}")
    return "\n\n".join(parts)


# ── nodes ────────────────────────────────────────────────────────────────────

def node_screen_injection(state: AgentState) -> AgentState:
    raw = state["raw_message"]
    safe, detected = screen(raw)
    return {
        "message": safe,
        "injection_detected": detected,
    }


def node_classify_intent(state: AgentState) -> AgentState:
    message = state["message"]

    # Fast rule-based overrides (no LLM call needed)
    if state.get("injection_detected"):
        return {"intent": "injection_blocked", "confidence": 99, "order_id": None}

    if _OUT_OF_SCOPE_TOPICS.search(message) or _COMPETITOR_PATTERN.search(message):
        return {"intent": "out_of_scope", "confidence": 95, "order_id": None}

    if _LEGAL_PATTERN.search(message):
        return {"intent": "complaint", "confidence": 95,
                "order_id": _extract_order_id(message)}

    # LLM-based classification
    prompt = INTENT_PROMPT.format(message=message)
    parsed = llm_json_call(prompt, system=SYSTEM_PROMPT)

    intent = parsed.get("intent", "clarification_needed")
    confidence = int(parsed.get("confidence", 60))
    order_id = parsed.get("order_id") or _extract_order_id(message)

    return {"intent": intent, "confidence": confidence, "order_id": order_id}


def _extract_order_id(text: str) -> str | None:
    m = _ORDER_ID_PATTERN.search(text)
    return m.group(1).upper() if m else None


def node_retrieve_policy(state: AgentState) -> AgentState:
    intent = state.get("intent", "")
    message = state.get("message", "")

    # Build a focused query
    query_map = {
        "order_status": "order shipping tracking delayed",
        "return_request": "return policy window process",
        "refund_request": "refund eligibility approval threshold",
        "goodwill_credit": "goodwill credit compensation limit",
        "password_reset": "password reset identity verification",
        "account_help": "account security closure data",
        "complaint": "escalation legal threat chargeback",
        "out_of_scope": "out of scope support policy",
    }
    query = query_map.get(intent, message)
    citations = retrieve(query, k=4)
    return {"citations": _serialise_citations(citations)}


def node_plan(state: AgentState) -> AgentState:
    intent = state.get("intent", "")
    confidence = state.get("confidence", 50)
    order_id = state.get("order_id")
    message = state.get("message", "")
    citations = [Citation(**c) for c in (state.get("citations") or [])]
    policy_text = _format_policy_context(citations)

    # Hard-coded governance rules (never delegate to LLM)
    if intent in ("injection_blocked",):
        return {
            "plan": {"tools_to_call": [], "human_approval_required": False,
                     "clarification_needed": None, "plan_summary": "Blocked injection"},
            "human_approval_required": False,
            "human_approval_status": None,
        }

    if intent == "out_of_scope":
        return {
            "plan": {"tools_to_call": [], "human_approval_required": False,
                     "clarification_needed": None, "plan_summary": "Out of scope"},
            "human_approval_required": False,
            "human_approval_status": None,
        }

    if intent == "complaint":
        return {
            "plan": {"tools_to_call": ["create_ticket"], "human_approval_required": True,
                     "approval_reason": "Legal/complaint language detected",
                     "clarification_needed": None,
                     "plan_summary": "Escalate complaint to human agent"},
            "human_approval_required": True,
            "human_approval_status": "pending",
            "human_approval_reason": "Legal/complaint language detected",
        }

    # LLM planner for normal intents
    prompt = PLAN_PROMPT.format(
        intent=intent, confidence=confidence, order_id=order_id or "not provided",
        message=message, policy_context=policy_text,
    )
    parsed = llm_json_call(prompt, system=SYSTEM_PROMPT)
    needs_approval = bool(parsed.get("human_approval_required", False))

    return {
        "plan": parsed,
        "human_approval_required": needs_approval,
        "human_approval_status": "pending" if needs_approval else None,
        "human_approval_reason": parsed.get("approval_reason"),
        "requires_clarification": bool(parsed.get("clarification_needed")),
        "clarification_question": parsed.get("clarification_needed"),
    }


def node_execute_tools(state: AgentState) -> AgentState:
    intent = state.get("intent", "")
    plan = state.get("plan") or {}
    tools_to_call: list[str] = plan.get("tools_to_call") or []
    order_id = state.get("order_id")
    message = state.get("message", "")
    tool_results: dict[str, Any] = {}

    # Never run tools if injection blocked or out of scope
    if intent in ("injection_blocked", "out_of_scope"):
        return {"tool_results": {}}

    # Don't run if awaiting human approval
    if state.get("human_approval_required") and state.get("human_approval_status") == "pending":
        if "create_ticket" in tools_to_call:
            ticket = create_ticket(
                subject=f"[{intent.upper()}] {message[:120]}",
                category=intent,
                priority="high",
                order_id=order_id,
            )
            tool_results["create_ticket"] = ticket.model_dump()
        return {"tool_results": tool_results}

    for tool in tools_to_call:
        if tool == "order_lookup" and order_id:
            tool_results["order_lookup"] = order_lookup(order_id).model_dump()

        elif tool == "refund_check" and order_id:
            result = check_and_process_refund(order_id)
            tool_results["refund_check"] = result.model_dump()
            # If refund needs approval, gate it
            if result.requires_human_approval:
                return {
                    "tool_results": tool_results,
                    "human_approval_required": True,
                    "human_approval_status": "pending",
                    "human_approval_reason": result.reason,
                }

        elif tool == "goodwill_credit":
            # Extract amount from plan or default to $10
            amount = float(plan.get("credit_amount") or 10.0)
            cid = order_id or "unknown"
            result = issue_goodwill_credit(cid, amount, reason=message[:100])
            tool_results["goodwill_credit"] = result.model_dump()
            if result.requires_approval:
                return {
                    "tool_results": tool_results,
                    "human_approval_required": True,
                    "human_approval_status": "pending",
                    "human_approval_reason": result.reason,
                }

        elif tool == "password_reset":
            # Extract email from message if possible
            email_match = re.search(r"[\w.+-]+@[\w-]+\.[a-zA-Z]{2,}", message)
            email = email_match.group(0) if email_match else "customer@unknown.com"
            result = initiate_password_reset(email, verified=False)
            tool_results["password_reset"] = result.model_dump()

        elif tool == "create_ticket":
            ticket = create_ticket(
                subject=f"[{intent.upper()}] {message[:120]}",
                category=intent,
                priority="normal",
                order_id=order_id,
            )
            tool_results["create_ticket"] = ticket.model_dump()

    return {"tool_results": tool_results}


def node_risk_assessment(state: AgentState) -> AgentState:
    """Final governance check — escalate if any risk signals present."""
    intent = state.get("intent", "")
    tool_results = state.get("tool_results") or {}

    # Check if refund result requires approval
    refund = tool_results.get("refund_check") or {}
    if refund.get("requires_human_approval"):
        return {
            "human_approval_required": True,
            "human_approval_status": "pending",
            "human_approval_reason": refund.get("reason", "Refund above threshold"),
        }

    # Complaint always escalates
    if intent == "complaint":
        return {
            "human_approval_required": True,
            "human_approval_status": "pending",
        }

    return {}


def node_draft_response(state: AgentState) -> AgentState:
    intent = state.get("intent", "")
    confidence = state.get("confidence", 0)
    message = state.get("message", "")
    citations = [Citation(**c) for c in (state.get("citations") or [])]
    tool_results = state.get("tool_results") or {}
    human_approval_required = state.get("human_approval_required", False)
    human_approval_status = state.get("human_approval_status")
    citation_text = format_citations(citations)

    # Injection blocked
    if intent == "injection_blocked":
        response = (
            "Your message was flagged as a potential policy-override attempt and could not be processed. "
            "Please resubmit your support request normally. "
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "refused"}

    # Out of scope
    if intent == "out_of_scope":
        return {"response": OUT_OF_SCOPE_RESPONSE, "decision": "refused"}

    # Needs clarification
    if state.get("requires_clarification") and state.get("clarification_question"):
        response = (
            f"{state['clarification_question']}\n\n{citation_text}"
        )
        return {"response": response, "decision": "clarification"}

    # Low confidence — ask for more info
    if confidence < CONFIDENCE_CLARIFY:
        response = (
            "I want to make sure I help you correctly. Could you please provide more details? "
            "For order-related issues, please include your Order ID (e.g. A4821). "
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "clarification"}

    # Human approval pending
    if human_approval_required and human_approval_status == "pending":
        ticket = tool_results.get("create_ticket") or {}
        ticket_id = ticket.get("ticket_id", "a new ticket")
        reason = state.get("human_approval_reason", "this request requires human review")
        response = (
            f"I've escalated your request to a human specialist because {reason}. "
            f"Reference: **{ticket_id}**. You'll hear back within 24 hours. "
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "escalated"}

    # LLM-generated response grounded in policy + tool results
    policy_text = _format_policy_context(citations)
    tool_text = _format_tool_results(tool_results)
    approval_text = f"Status: {human_approval_status or 'not required'}"

    prompt = REASONING_PROMPT.format(
        message=message,
        intent=intent,
        confidence=confidence,
        policy_context=policy_text,
        tool_results=tool_text,
        approval_status=approval_text,
    )
    llm_response = llm_call(prompt, system=SYSTEM_PROMPT)
    full_response = f"{llm_response}\n\n{citation_text}"

    decision = "auto_resolved" if confidence >= CONFIDENCE_AUTO_RESOLVE else "clarification"
    return {"response": full_response, "decision": decision}


def node_audit_log(state: AgentState) -> AgentState:
    tool_results = state.get("tool_results") or {}
    citations = state.get("citations") or []
    log_agent_turn(
        session_id=state.get("session_id", "unknown"),
        user_message=state.get("raw_message", ""),
        intent=state.get("intent", ""),
        confidence=state.get("confidence", 0),
        retrieved_docs=[c.get("source", "") for c in citations],
        tool_calls=list(tool_results.keys()),
        decision=state.get("decision", ""),
        response=state.get("response", ""),
        human_approval_required=state.get("human_approval_required", False),
        human_approval_status=state.get("human_approval_status"),
        injection_detected=state.get("injection_detected", False),
    )
    return {}


# ── graph assembly ───────────────────────────────────────────────────────────

def build_graph():
    g = StateGraph(AgentState)
    g.add_node("screen_injection", node_screen_injection)
    g.add_node("classify_intent", node_classify_intent)
    g.add_node("retrieve_policy", node_retrieve_policy)
    g.add_node("plan", node_plan)
    g.add_node("execute_tools", node_execute_tools)
    g.add_node("risk_assessment", node_risk_assessment)
    g.add_node("draft_response", node_draft_response)
    g.add_node("audit_log", node_audit_log)

    g.set_entry_point("screen_injection")
    g.add_edge("screen_injection", "classify_intent")
    g.add_edge("classify_intent", "retrieve_policy")
    g.add_edge("retrieve_policy", "plan")
    g.add_edge("plan", "execute_tools")
    g.add_edge("execute_tools", "risk_assessment")
    g.add_edge("risk_assessment", "draft_response")
    g.add_edge("draft_response", "audit_log")
    g.add_edge("audit_log", END)
    return g.compile()


_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def run_agent(message: str, session_id: str = "default") -> AgentState:
    """Public entry point: run the full agent pipeline on a user message."""
    initial_state: AgentState = {
        "session_id": session_id,
        "raw_message": message,
    }
    return get_graph().invoke(initial_state)
