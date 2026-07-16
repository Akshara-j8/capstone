# Customer Support Resolution Agent

A production-ready AI agent that automates customer support tickets using **LangGraph**, **OpenRouter LLM**, **FAISS RAG**, and **Streamlit** — with full governance, audit trail, and human-approval gates.

---

## Architecture

```
Customer Message
       │
       ▼
[1] Injection Guard        ← blocks instruction-override attempts; logs to audit
       │
       ▼
[2] Intent Classifier      ← LLM + rule-based (order_status / refund / complaint / …)
       │
       ▼
[3] RAG Retrieval          ← FAISS + SentenceTransformers → top-4 policy chunks
       │
       ▼
[4] Planner                ← LLM decides tools, flags need for human approval
       │
       ▼
[5] Tool Execution         ← order_lookup · refund_check · goodwill_credit
       │                      password_reset · create_ticket
       ▼
[6] Risk Assessment        ← enforces governance: refund>$100, legal, fraud → escalate
       │
       ▼
[7] Draft Response         ← LLM generates grounded reply with policy citations
       │
       ▼
[8] Audit Log              ← every turn logged to database/audit_logs.jsonl
```

**Confidence thresholds:** ≥90 Auto-Resolve · 70–89 Clarify · <70 Escalate

---

## Quick Start

### 1. Clone / extract the project
```bash
cd customer_support_agent
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure environment
```bash
cp .env.example .env
# Edit .env and set your key:
# OPENROUTER_API_KEY=sk-or-xxxxxxxxxxxx
```

Get a free API key at **https://openrouter.ai**

Default model: `google/gemma-3-27b-it:free` (free tier, no credit card needed)

### 4. Build the FAISS index
```bash
python rag/ingest.py
```

### 5. Run the app
```bash
streamlit run app.py
```

Opens at **http://localhost:8501**

### 6. Run the evaluation suite
```bash
python evaluation/eval_suite.py
# Report saved to evaluation/eval_report.md
```

---

## Project Structure

```
customer_support_agent/
├── app.py                    # Streamlit UI
├── .env.example              # API key template
├── requirements.txt
├── README.md
│
├── config/
│   └── settings.py           # Loads .env, exposes typed constants
│
├── agent/
│   ├── graph.py              # LangGraph workflow (8 nodes)
│   ├── injection_guard.py    # Prompt-injection defence
│   ├── llm.py                # OpenRouter client
│   └── prompts.py            # All LLM prompt templates
│
├── rag/
│   ├── embedder.py           # SentenceTransformer singleton
│   ├── ingest.py             # Builds FAISS index from knowledge_base/
│   └── retriever.py          # retrieve() → list[Citation]
│
├── tools/
│   ├── audit_logger.py       # Append-only JSONL audit log
│   ├── order_lookup.py       # Reads database/orders.json
│   ├── refund_tool.py        # Refund check + $100 governance gate
│   ├── goodwill_tool.py      # Credit issue + $10 auto-cap
│   ├── password_reset.py     # Reset link with identity verification
│   └── ticket_tool.py        # Creates escalation tickets
│
├── knowledge_base/           # 7 policy markdown files
│   ├── faq.md
│   ├── refund_policy.md
│   ├── shipping_policy.md
│   ├── returns_policy.md
│   ├── password_policy.md
│   ├── goodwill_policy.md
│   └── privacy_policy.md
│
├── database/
│   ├── orders.json           # 5 sample orders
│   ├── customers.json        # 5 sample customers
│   ├── tickets.json          # Support tickets (updated at runtime)
│   └── audit_logs.jsonl      # Append-only audit trail
│
└── evaluation/
    ├── eval_suite.py         # 8 automated test scenarios
    └── eval_report.md        # Generated report
```

---

## Governance Rules (Never Bypassed)

| Condition | Action |
|-----------|--------|
| Refund > $100 | Human approval required |
| Legal / chargeback / fraud language | Escalate immediately |
| Account closure | Human approval required |
| Goodwill credit > $10 | Supervisor approval required |
| Prompt injection detected | Block + log + refuse |
| Out-of-scope topic | Polite refusal |

---

## Streamlit UI Panels

**Left panel:** Conversation thread + human-approval banner + Send button  
**Right panel:** Detected intent · Confidence meter · Policy citations · Tool execution panel · Order details · Escalation status  
**Sidebar:** Navigation · Demo scenarios (8 pre-loaded) · Ticket history · Knowledge Base viewer · Audit timeline

---

## Future Improvements

- Multi-turn memory with LangGraph checkpointing
- Real database (PostgreSQL) replacing JSON files
- Webhook notifications for escalation tickets
- A/B testing different LLM models via OpenRouter
- Fine-tuned intent classifier to remove LLM dependency for classification
- Customer authentication and session binding
