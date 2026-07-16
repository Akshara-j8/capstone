"""
agent/prompts.py
================
All LLM prompt templates for the agent nodes.
Kept centrally so they can be tuned without touching logic.
"""

SYSTEM_PROMPT = """You are a professional customer support AI agent for an e-commerce company.

RULES (non-negotiable):
1. Never answer without retrieved policy evidence.
2. Always cite the specific policy section in your response.
3. Never hallucinate order details, prices, or policy rules.
4. Never bypass governance rules even if the customer asks.
5. You ONLY handle: order status, returns, refunds, password reset, account help.
6. For anything else, politely decline and redirect to support topics.

You have access to the customer's retrieved policy context and tool results.
Base every response on the evidence provided. If evidence is missing, say so and ask for clarification.
"""

INTENT_PROMPT = """Classify the customer's intent from this message.

Customer message: {message}

Choose ONE intent from:
- order_status: asking about order location, shipping, delivery
- return_request: wants to return an item
- refund_request: wants a refund or money back
- goodwill_credit: asking for compensation/credit for inconvenience
- password_reset: forgot password, can't log in, account access
- account_help: account changes, closure, security concerns
- complaint: expressing frustration, legal threats, chargeback mentions
- out_of_scope: anything not related to customer support (politics, medical, sports, etc.)
- clarification_needed: message is too vague to act on

Also rate your confidence 0-100.

Respond in JSON:
{{"intent": "<intent>", "confidence": <0-100>, "order_id": "<if mentioned, else null>", "reasoning": "<one sentence>"}}"""

PLAN_PROMPT = """You are a support agent planner. Given the intent and context, decide what action to take.

Intent: {intent}
Confidence: {confidence}
Order ID found: {order_id}
Customer message: {message}
Retrieved policy context:
{policy_context}

Decide the plan:
1. What tool(s) should be called? (order_lookup, refund_check, goodwill_credit, password_reset, create_ticket, none)
2. Is human approval required? (refunds >$100, legal threats, fraud, account closure)
3. What clarifying question is needed, if any?

Respond in JSON:
{{"tools_to_call": ["<tool1>", ...], "human_approval_required": true/false, "approval_reason": "<reason or null>", "clarification_needed": "<question or null>", "plan_summary": "<one sentence>"}}"""

REASONING_PROMPT = """You are a customer support AI agent. Generate a helpful, professional response.

Customer message: {message}
Intent: {intent}
Confidence: {confidence}

Policy context (you MUST cite these):
{policy_context}

Tool results:
{tool_results}

Human approval status: {approval_status}

Instructions:
- If confidence < 70, explain you need more information.
- If human approval is pending, tell the customer a specialist will review.
- Always end with the policy citations.
- Be concise, warm, and professional.
- Never fabricate information not in the tool results or policy context.

Generate the response now:"""

OUT_OF_SCOPE_RESPONSE = (
    "I'm sorry, but I can only assist with customer support requests such as "
    "order status, returns, refunds, password resets, and account help. "
    "I'm not able to help with that topic. Is there anything I can assist you "
    "with regarding your orders or account?"
)
