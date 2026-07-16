"""Test escalation ticket creation for each escalation path."""
import json
from pathlib import Path
from agent.graph import run_agent

DB = Path("database/tickets.json")

# Start fresh
DB.write_text("{}", encoding="utf-8")

tests = [
    # (session, message, expected_decision)
    ("s1", "My smart watch order D1156 is defective. I want a full refund of $249.99.", "escalated"),
    ("s2", "I am going to sue your company and file a chargeback!", "escalated"),
]

for session, msg, expected in tests:
    r = run_agent(msg, session_id=session)
    decision = r.get("decision")
    resp = (r.get("response") or "").encode("ascii", errors="replace").decode("ascii")[:200]
    ok = "PASS" if decision == expected else "FAIL"
    print(f"[{ok}] msg={msg[:60]!r}")
    print(f"      decision={decision} (expected {expected})")
    print(f"      response: {resp}")
    print()

# Check tickets.json
tickets = json.loads(DB.read_text(encoding="utf-8"))
print(f"Tickets created: {len(tickets)}")
for tid, t in tickets.items():
    print(f"  {tid}: category={t['category']} priority={t['priority']} customer={t['customer_id']} order={t['order_id']}")
    print(f"       escalation_reason={t.get('escalation_reason','')[:80]}")
