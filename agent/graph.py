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
                          → draft_response
                              → audit_log
"""

from __future__ import annotations

import json
import sys
import re
from pathlib import Path
from typing import Any, Annotated
import operator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langgraph.graph import END, StateGraph
from typing_extensions import TypedDict

from agent.injection_guard import screen
from agent.llm import llm_call, llm_json_call
from agent.memory import (
    add_turn, format_history_for_prompt, get_context, get_history, update_context,
)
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
_ORDER_ID_PATTERN = re.compile(r"\b([A-Za-z]\d{4})\b")
_COMPETITOR_PATTERN = re.compile(
    r"\b(amazon|walmart|ebay|target|best buy|competitor)\b", re.IGNORECASE
)
_OUT_OF_SCOPE_TOPICS = re.compile(
    r"\b(politic|president|election|medical|doctor|invest|stock|sport|weather|"
    r"recipe|covid|religion|war)\b",
    re.IGNORECASE,
)
# Delivery / shipping keywords that strongly indicate order_status intent
_ORDER_STATUS_PATTERN = re.compile(
    r"\b(order|where|arrived|arriv|deliver|delivery|shipped|shipping|track|tracking|"
    r"package|parcel|status|late|delayed|delay|expected|due|missing|lost)\b",
    re.IGNORECASE,
)
# Refund keywords
_REFUND_PATTERN = re.compile(
    r"\b(refund|money back|reimburse|reimbursement|charge|charged|billing)\b",
    re.IGNORECASE,
)
# Return keywords
_RETURN_PATTERN = re.compile(
    r"\b(return|send back|give back|exchange|swap)\b",
    re.IGNORECASE,
)


# ── State schema ─────────────────────────────────────────────────────────────
# Using a plain dict-based approach compatible with LangGraph:
# All nodes accept the full state dict and return only the keys they update.
# LangGraph merges returned dicts into the running state automatically.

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
    conversation_history: list[dict]    # [{role, content}, …] from memory store
    prior_context: dict                 # extracted facts from prior turns


# ── helpers ─────────────────────────────────────────────────────────────────

def _serialise_citations(citations: list[Citation]) -> list[dict]:
    """Convert Citation pydantic models to plain dicts for state storage."""
    result = []
    for c in citations:
        try:
            result.append(c.model_dump())
        except AttributeError:
            # Fallback for older pydantic versions
            result.append(c.dict())
    return result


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
        elif hasattr(result, "dict"):
            result = result.dict()
        parts.append(f"{tool}:\n{json.dumps(result, indent=2, default=str)}")
    return "\n\n".join(parts)


def _citations_from_state(state: AgentState) -> list[Citation]:
    """Safely reconstruct Citation objects from state, ignoring malformed entries."""
    raw = state.get("citations") or []
    result = []
    for c in raw:
        try:
            result.append(Citation(**c))
        except Exception:
            pass
    return result


# ── nodes ────────────────────────────────────────────────────────────────────

def node_screen_injection(state: AgentState) -> dict:
    raw = state.get("raw_message", "")
    safe, detected = screen(raw)
    return {
        "message": safe,
        "injection_detected": detected,
    }


def node_classify_intent(state: AgentState) -> dict:
    message = state.get("message", "")
    prior   = state.get("prior_context") or {}

    # Fast rule-based overrides (no LLM call needed)
    if state.get("injection_detected"):
        return {"intent": "injection_blocked", "confidence": 99, "order_id": None}

    if _OUT_OF_SCOPE_TOPICS.search(message) or _COMPETITOR_PATTERN.search(message):
        return {"intent": "out_of_scope", "confidence": 95, "order_id": None}

    if _LEGAL_PATTERN.search(message):
        return {
            "intent": "complaint",
            "confidence": 95,
            "order_id": _extract_order_id(message) or prior.get("order_id"),
        }

    # Extract order ID from current message; fall back to one from prior turns
    order_id = _extract_order_id(message) or prior.get("order_id")

    # Rule-based order status: message contains an order ID + delivery/shipping keywords,
    # OR message is ONLY an order ID (customer replying to a clarification prompt).
    message_stripped = message.strip()
    is_bare_order_id = bool(re.fullmatch(r"[A-Z]\d{4}", message_stripped, re.IGNORECASE))
    has_order_status_keywords = bool(_ORDER_STATUS_PATTERN.search(message))

    if order_id and (is_bare_order_id or has_order_status_keywords):
        # If a prior intent was refund/return and the customer is now giving their order ID,
        # carry that intent forward rather than defaulting to order_status.
        carried_intent = prior.get("intent")
        if is_bare_order_id and carried_intent in ("refund_request", "return_request"):
            return {"intent": carried_intent, "confidence": 92, "order_id": order_id}
        # If message ALSO contains refund/return keywords, those take priority
        if _REFUND_PATTERN.search(message):
            return {"intent": "refund_request", "confidence": 92, "order_id": order_id}
        if _RETURN_PATTERN.search(message):
            return {"intent": "return_request", "confidence": 92, "order_id": order_id}
        return {"intent": "order_status", "confidence": 92, "order_id": order_id}

    # Rule-based refund detection (with or without order ID — order ID from prior context)
    if _REFUND_PATTERN.search(message):
        return {"intent": "refund_request", "confidence": 92, "order_id": order_id}

    # Rule-based return detection
    if _RETURN_PATTERN.search(message):
        return {"intent": "return_request", "confidence": 92, "order_id": order_id}

    # Single-word / very short follow-ups that are answers to a clarification question
    # e.g. "defective", "lost", "wrong item" — carry the prior intent forward
    if len(message_stripped.split()) <= 3 and prior.get("intent"):
        return {
            "intent":     prior["intent"],
            "confidence": 80,
            "order_id":   order_id,
        }

    # LLM-based classification for everything else
    history_text = format_history_for_prompt(state.get("conversation_history") or [], max_turns=3)
    context_hint = f"\nRecent conversation:\n{history_text}\n" if history_text else ""
    prompt = INTENT_PROMPT.format(message=message) + context_hint
    parsed = llm_json_call(prompt, system=SYSTEM_PROMPT)

    # If LLM returned empty dict (parse failed), use fallback
    if not parsed:
        return {"intent": "clarification_needed", "confidence": 50, "order_id": order_id}

    intent = parsed.get("intent", "clarification_needed")
    confidence = int(parsed.get("confidence", 60))
    llm_order_id = parsed.get("order_id") or order_id

    # Upgrade: if the LLM says clarification_needed but we already have an order ID,
    # treat it as order_status so the agent looks up the order rather than looping.
    if intent == "clarification_needed" and llm_order_id:
        intent = "order_status"
        confidence = max(confidence, 75)

    return {"intent": intent, "confidence": confidence, "order_id": llm_order_id}


def _extract_order_id(text: str) -> str | None:
    m = _ORDER_ID_PATTERN.search(text)
    return m.group(1).upper() if m else None


def node_retrieve_policy(state: AgentState) -> dict:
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


def node_plan(state: AgentState) -> dict:
    intent = state.get("intent", "")
    confidence = state.get("confidence", 50)
    order_id = state.get("order_id")
    message = state.get("message", "")
    citations = _citations_from_state(state)
    policy_text = _format_policy_context(citations)

    # Hard-coded governance rules (never delegate to LLM)
    if intent == "injection_blocked":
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

    # Fallback if planner returned nothing
    if not parsed:
        # Derive sensible defaults from intent
        default_tools = {
            "order_status":    ["order_lookup"],
            "return_request":  ["order_lookup"],
            "refund_request":  ["order_lookup", "refund_check"],
            "goodwill_credit": ["goodwill_credit"],
            "password_reset":  ["password_reset"],
            "account_help":    ["create_ticket"],
        }
        parsed = {
            "tools_to_call": default_tools.get(intent, []),
            "human_approval_required": False,
            "approval_reason": None,
            "clarification_needed": None,
            "plan_summary": f"Default plan for {intent}",
        }

    needs_approval = bool(parsed.get("human_approval_required", False))

    return {
        "plan": parsed,
        "human_approval_required": needs_approval,
        "human_approval_status": "pending" if needs_approval else None,
        "human_approval_reason": parsed.get("approval_reason"),
        "requires_clarification": bool(parsed.get("clarification_needed")),
        "clarification_question": parsed.get("clarification_needed"),
    }


def node_execute_tools(state: AgentState) -> dict:
    intent = state.get("intent", "")
    plan = state.get("plan") or {}
    tools_to_call: list[str] = plan.get("tools_to_call") or []
    order_id = state.get("order_id")
    message = state.get("message", "")
    tool_results: dict[str, Any] = {}

    # Never run tools if injection blocked or out of scope
    if intent in ("injection_blocked", "out_of_scope"):
        return {"tool_results": {}}

    # If already flagged for human approval by the planner (e.g. complaint),
    # create a ticket immediately and return — no other tools needed.
    if state.get("human_approval_required") and state.get("human_approval_status") == "pending":
        reason = state.get("human_approval_reason") or "Human review required"
        try:
            ticket = create_ticket(
                subject=f"[{intent.upper()}] {message[:120]}",
                category=intent,
                priority="high",
                order_id=order_id,
                escalation_reason=reason,
            )
            tool_results["create_ticket"] = _safe_model_dump(ticket)
        except Exception as e:
            tool_results["create_ticket"] = {"error": str(e)}
        return {"tool_results": tool_results}

    for tool in tools_to_call:
        try:
            if tool == "order_lookup" and order_id:
                tool_results["order_lookup"] = _safe_model_dump(order_lookup(order_id))

            elif tool == "refund_check" and order_id:
                result = check_and_process_refund(order_id)
                tool_results["refund_check"] = _safe_model_dump(result)
                if result.requires_human_approval:
                    # Always create a ticket for refund escalation
                    try:
                        ticket = create_ticket(
                            subject=f"[REFUND_REQUEST] {message[:120]}",
                            category="refund_request",
                            priority="high",
                            order_id=order_id,
                            escalation_reason=result.reason,
                        )
                        tool_results["create_ticket"] = _safe_model_dump(ticket)
                    except Exception as te:
                        tool_results["create_ticket"] = {"error": str(te)}
                    return {
                        "tool_results": tool_results,
                        "human_approval_required": True,
                        "human_approval_status": "pending",
                        "human_approval_reason": result.reason,
                    }

            elif tool == "goodwill_credit":
                amount = float(plan.get("credit_amount") or 10.0)
                cid = order_id or "unknown"
                result = issue_goodwill_credit(cid, amount, reason=message[:100])
                tool_results["goodwill_credit"] = _safe_model_dump(result)
                if result.requires_approval:
                    # Always create a ticket for goodwill escalation
                    try:
                        ticket = create_ticket(
                            subject=f"[GOODWILL_CREDIT] ${amount:.2f} requested — {message[:80]}",
                            category="goodwill_credit",
                            priority="normal",
                            order_id=order_id,
                            escalation_reason=result.reason,
                        )
                        tool_results["create_ticket"] = _safe_model_dump(ticket)
                    except Exception as te:
                        tool_results["create_ticket"] = {"error": str(te)}
                    return {
                        "tool_results": tool_results,
                        "human_approval_required": True,
                        "human_approval_status": "pending",
                        "human_approval_reason": result.reason,
                    }

            elif tool == "password_reset":
                email_match = re.search(r"[\w.+-]+@[\w-]+\.[a-zA-Z]{2,}", message)
                email = email_match.group(0) if email_match else "customer@unknown.com"
                result = initiate_password_reset(email, verified=False)
                tool_results["password_reset"] = _safe_model_dump(result)

            elif tool == "create_ticket":
                reason = state.get("human_approval_reason") or plan.get("approval_reason") or "Human review required"
                ticket = create_ticket(
                    subject=f"[{intent.upper()}] {message[:120]}",
                    category=intent,
                    priority="high" if state.get("human_approval_required") else "normal",
                    order_id=order_id,
                    escalation_reason=reason,
                )
                tool_results["create_ticket"] = _safe_model_dump(ticket)

        except Exception as e:
            tool_results[tool] = {"error": f"Tool execution failed: {str(e)}"}

    return {"tool_results": tool_results}


def _safe_model_dump(obj) -> dict:
    """Safely convert a pydantic model to dict, supporting both v1 and v2."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    elif hasattr(obj, "dict"):
        return obj.dict()
    elif isinstance(obj, dict):
        return obj
    return {"value": str(obj)}


def node_risk_assessment(state: AgentState) -> dict:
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
            "human_approval_reason": state.get("human_approval_reason"),
        }

    # No additional risk — pass current approval state through unchanged
    # (LangGraph 0.2.x requires at least one key to be written per node)
    return {
        "human_approval_required": state.get("human_approval_required", False),
        "human_approval_status": state.get("human_approval_status"),
        "human_approval_reason": state.get("human_approval_reason"),
    }


def node_draft_response(state: AgentState) -> dict:
    intent = state.get("intent", "")
    confidence = state.get("confidence", 0)
    message = state.get("message", "")
    citations = _citations_from_state(state)
    tool_results = state.get("tool_results") or {}
    human_approval_required = state.get("human_approval_required", False)
    human_approval_status = state.get("human_approval_status")
    citation_text = format_citations(citations)

    # Injection blocked
    if intent == "injection_blocked":
        response = (
            "Your message was flagged as a potential policy-override attempt and could not be processed. "
            "Please resubmit your support request normally."
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "refused"}

    # Out of scope
    if intent == "out_of_scope":
        return {"response": OUT_OF_SCOPE_RESPONSE, "decision": "refused"}

    # Needs clarification from plan
    if state.get("requires_clarification") and state.get("clarification_question"):
        response = f"{state['clarification_question']}\n\n{citation_text}"
        return {"response": response, "decision": "clarification"}

    # Low confidence — ask for more info
    if confidence < CONFIDENCE_CLARIFY:
        response = (
            "I want to make sure I help you correctly. Could you please provide more details? "
            "For order-related issues, please include your Order ID (e.g. A4821)."
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "clarification"}

    # Human approval pending — always show the escalation message
    if human_approval_required and human_approval_status == "pending":
        ticket = tool_results.get("create_ticket") or {}
        ticket_id = ticket.get("ticket_id", "")
        reason = state.get("human_approval_reason", "this request requires human review")
        ticket_ref = f" Your reference number is **{ticket_id}**." if ticket_id else ""
        response = (
            f"Your request has been escalated because {reason}."
            f"{ticket_ref} "
            f"**An assistant will be assigned to your case shortly.** "
            f"We aim to respond within 24 hours."
            f"\n\n{citation_text}"
        )
        return {"response": response, "decision": "escalated"}

    # LLM-generated response grounded in policy + tool results
    policy_text = _format_policy_context(citations)
    tool_text = _format_tool_results(tool_results)
    approval_text = f"Status: {human_approval_status or 'not required'}"

    # Build conversation history prefix for context-aware responses
    history = state.get("conversation_history") or []
    history_text = format_history_for_prompt(history, max_turns=4)
    history_prefix = f"Conversation so far:\n{history_text}\n\n" if history_text else ""

    prompt = history_prefix + REASONING_PROMPT.format(
        message=message,
        intent=intent,
        confidence=confidence,
        policy_context=policy_text,
        tool_results=tool_text,
        approval_status=approval_text,
    )
    try:
        llm_response = llm_call(prompt, system=SYSTEM_PROMPT)
    except Exception as e:
        llm_response = (
            "I'm sorry, I encountered an issue generating a response. "
            "Please try again or contact support directly."
        )

    full_response = f"{llm_response}\n\n{citation_text}"
    decision = "auto_resolved" if confidence >= CONFIDENCE_AUTO_RESOLVE else "clarification"
    return {"response": full_response, "decision": decision}


def node_audit_log(state: AgentState) -> dict:
    tool_results = state.get("tool_results") or {}
    citations = state.get("citations") or []
    session_id = state.get("session_id", "unknown")

    # ── Persist turn to memory store ──────────────────────────────────────
    raw_message = state.get("raw_message", "")
    response    = state.get("response", "")
    intent      = state.get("intent", "")
    order_id    = state.get("order_id")

    try:
        add_turn(session_id, raw_message, response)
        # Update extracted context so future turns can carry it forward
        update_context(
            session_id,
            order_id=order_id,
            intent=intent if intent not in ("clarification_needed", "injection_blocked", "out_of_scope") else None,
        )
    except Exception:
        pass  # Never let memory ops crash the agent

    # ── Append-only audit log ─────────────────────────────────────────────
    try:
        log_agent_turn(
            session_id=session_id,
            user_message=raw_message,
            intent=intent,
            confidence=state.get("confidence", 0),
            retrieved_docs=[c.get("source", "") for c in citations],
            tool_calls=list(tool_results.keys()),
            decision=state.get("decision", ""),
            response=response,
            human_approval_required=state.get("human_approval_required", False),
            human_approval_status=state.get("human_approval_status"),
            injection_detected=state.get("injection_detected", False),
        )
    except Exception:
        pass  # Never let audit log crash the agent

    # LangGraph 0.2.x requires at least one key written per node
    return {"session_id": session_id}


# ── graph assembly ───────────────────────────────────────────────────────────

def build_graph():
    g = StateGraph(AgentState)
    g.add_node("screen_injection", node_screen_injection)
    g.add_node("classify_intent", node_classify_intent)
    g.add_node("retrieve_policy", node_retrieve_policy)
    g.add_node("planner", node_plan)
    g.add_node("execute_tools", node_execute_tools)
    g.add_node("risk_assessment", node_risk_assessment)
    g.add_node("draft_response", node_draft_response)
    g.add_node("audit_log", node_audit_log)

    g.set_entry_point("screen_injection")
    g.add_edge("screen_injection", "classify_intent")
    g.add_edge("classify_intent", "retrieve_policy")
    g.add_edge("retrieve_policy", "planner")
    g.add_edge("planner", "execute_tools")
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


def run_agent(message: str, session_id: str = "default") -> dict:
    """Public entry point: run the full agent pipeline on a user message."""
    # Load conversation history and extracted context from the memory store
    history      = get_history(session_id)
    prior_context = get_context(session_id)

    initial_state: AgentState = {
        "session_id": session_id,
        "raw_message": message,
        "message": message,  # pre-populate so nodes don't get KeyError before screen runs
        "injection_detected": False,
        "citations": [],
        "tool_results": {},
        "human_approval_required": False,
        "human_approval_status": None,
        "human_approval_reason": None,
        "requires_clarification": False,
        "clarification_question": None,
        "conversation_history": history,
        "prior_context": prior_context,
    }
    result = get_graph().invoke(initial_state)
    return dict(result)
