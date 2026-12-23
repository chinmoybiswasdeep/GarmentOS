"""The finance dispute agent's workflow, checks and approval, with the model replaced by scripted replies.

No model is called here, so these tests say nothing about draft quality (see scripts/evaluation/evaluate_agent.py,
run against the real model). They check the workflow around it: grounding checks, the single retry, failures,
the approval gate bound to the exact draft, and that approval records a dispute and sends nothing.
"""

import json

import pytest
from sqlalchemy import text
from textileflow.ai import provider
from textileflow.services import finance_agent as agent

pytestmark = pytest.mark.usefixtures("search_model")


@pytest.fixture
def full_ai(app, monkeypatch):
    from textileflow import config

    monkeypatch.setenv("TEXTILEFLOW_MODE", "FULL_AI")
    config.get_settings.cache_clear()


def facts_in(messages) -> dict:
    content = messages[1]["content"]
    return json.loads(content.split("(JSON):\n", 1)[1].split("\n\nPolicy sections:", 1)[0])


def good_draft(messages) -> str:
    f = facts_in(messages)
    cite = messages[1]["content"].split('<source cite="', 1)[1].split('"', 1)[0]
    issue = f["issues"][0]
    return json.dumps(
        {
            "reviewer_note": f"Invoice {f['invoice_no']} does not match purchase order {f['purchase_order']}: "
            f"{issue['message'].lower()}. The amount at risk is {f['amount_at_risk']} {f['currency']}.",
            "supplier_letter": f"Dear {f['supplier']}, regarding invoice {f['invoice_no']} for purchase order "
            f"{f['purchase_order']}: {issue['message'].lower()}. Please send a credit note for "
            f"{f['amount_at_risk']} {f['currency']} or a corrected invoice.",
            "policy_citations": [cite],
        }
    )


@pytest.fixture
def scripted(monkeypatch):
    replies: list = []

    def fake_chat(messages, **_):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        content = reply(messages) if callable(reply) else reply
        return provider.Reply(content=content, prompt_tokens=500, completion_tokens=150, latency_ms=5)

    monkeypatch.setattr(provider, "chat", fake_chat)
    return replies


@pytest.fixture
def open_match(as_role):
    finance = as_role("finance.officer")
    assert finance.post("/api/v1/finance/matching/run").status_code == 200
    items = finance.get(
        "/api/v1/finance/matches", params={"issue": "PRICE_ABOVE_ORDER", "review": "OPEN"}
    ).json()
    return items["items"][0]


def draft(client, match_id, expect=200):
    r = client.post(f"/api/v1/finance/matches/{match_id}/dispute-draft")
    assert r.status_code == expect, r.text
    return r.json()


def decide(
    client, run, decision="approve", comment="Checked against the PO and receipt", sha=None, expect=200
):
    body = {
        "decision": decision,
        "comment": comment,
        "payload_sha256": sha or run["output"]["payload_sha256"],
    }
    r = client.post(f"/api/v1/ai/runs/{run['run_id']}/decision", json=body)
    assert r.status_code == expect, r.text
    return r.json()


# The checks, as pure functions.

FACTS = {
    "invoice_no": "SI-100",
    "purchase_order": "SPO-100",
    "currency": "USD",
    "amount_at_risk": "91.18",
    "invoiced": [{"unit_price": "0.0678", "price_difference_percent": "5.9"}],
}
SOURCES = [
    {"anchor": "fin-2", "body": "A unit price up to 0.5 percent above the purchase order price is accepted."}
]


def checked(note, letter, cites=("fin-2",)):
    return agent.check_draft(
        {"reviewer_note": note, "supplier_letter": letter, "policy_citations": list(cites)}, FACTS, SOURCES
    )


LONG = " and the order price was agreed in writing before shipment by procurement and finance together"


def test_a_grounded_draft_passes():
    letter = f"Invoice SI-100 for SPO-100 is 5.9 percent above the order, 91.18 USD at risk per fin-2{LONG}."
    assert checked(f"The price is 0.0678, which is 5.9 percent above order{LONG}.", letter) == []


def test_the_checks_catch_invented_figures_missing_references_and_false_claims():
    letter = f"Invoice SI-100 for SPO-100 is 7.5 percent above the order{LONG}."
    assert any("7.5" in p for p in checked(f"Price too high{LONG}.", letter))
    assert any("must name SPO-100" in p for p in checked(f"Price too high{LONG}.", f"Invoice SI-100{LONG}."))
    assert any("not among" in p for p in checked(f"Price too high{LONG}.", letter, ("fin-9",)))
    paid = f"Invoice SI-100 for SPO-100 has been paid{LONG}."
    assert any("paid, approved or sent" in p for p in checked(f"Price too high{LONG}.", paid))


def test_replies_must_be_the_json_object():
    good = '{"reviewer_note": "a", "supplier_letter": "b", "policy_citations": ["fin-2"]}'
    assert agent.parse_reply(f"Here it is:\n```json\n{good}\n```")["policy_citations"] == ["fin-2"]
    assert agent.parse_reply('{"reviewer_note": "a", "supplier_letter": "b"}') == {}
    assert agent.parse_reply('{"reviewer_note": 1, "supplier_letter": "b", "policy_citations": []}') == {}
    assert agent.parse_reply("no json here") == {}


# The workflow through the API.


def test_a_draft_waits_for_someone_else_to_approve_it(full_ai, scripted, as_role, open_match, engine):
    finance, owner = as_role("finance.officer"), as_role("factory.owner")
    scripted.append(good_draft)
    run = draft(finance, open_match["id"])
    assert run["status"] == "AWAITING_APPROVAL", run
    trace = finance.get(f"/api/v1/ai/runs/{run['run_id']}").json()
    assert [s["kind"] for s in trace["steps"]] == ["tool", "retrieve", "llm", "check"]
    assert trace["can_decide"] is False  # not the person who asked for it

    assert decide(finance, run, expect=403)["code"] == "own_draft"
    assert decide(owner, run, sha="0" * 64, expect=409)["code"] == "draft_changed"
    assert decide(owner, run, comment="ok", expect=422)["code"] == "reason_required"
    assert decide(as_role("merchandiser"), run, expect=403)["code"] == "forbidden"
    assert owner.get(f"/api/v1/ai/runs/{run['run_id']}").json()["can_decide"] is True

    assert decide(owner, run)["status"] == "APPROVED"
    detail = finance.get(f"/api/v1/finance/matches/{open_match['id']}").json()
    assert detail["review"] == "DISPUTED" and f"AI run {run['run_id']}" in detail["review_comment"]
    assert decide(owner, run, expect=409)["code"] == "already_decided"
    with engine.connect() as c:
        actions = c.execute(text("SELECT action FROM audit_log WHERE entity_type = 'ai_run'")).scalars().all()
    assert "ai_run.approved" in actions


def test_one_retry_then_failure(full_ai, scripted, as_role, open_match):
    finance = as_role("finance.officer")
    scripted += ["not json", good_draft]
    assert draft(finance, open_match["id"])["status"] == "AWAITING_APPROVAL"

    other = finance.get("/api/v1/finance/matches", params={"review": "OPEN", "size": 100}).json()
    match_id = next(m["id"] for m in other["items"] if m["id"] != open_match["id"])
    invented = lambda m: good_draft(m).replace("Please send", "Please pay 12345.67 and send")  # noqa: E731
    scripted += [invented, invented]
    failed = draft(finance, match_id)
    assert failed["status"] == "FAILED" and "after a retry" in failed["error"]
    assert "12345.67" in failed["output"]["problems"][0]

    scripted += [
        provider.AiUnavailable("ai_unreachable", "down"),
        provider.AiUnavailable("ai_unreachable", "down"),
    ]
    down = draft(finance, match_id)
    assert down["status"] == "FAILED" and down["error"] == "down"


def test_a_draft_goes_stale_when_the_match_changes(full_ai, scripted, as_role, open_match):
    finance, owner = as_role("finance.officer"), as_role("factory.owner")
    scripted.append(good_draft)
    run = draft(finance, open_match["id"])
    r = finance.post(
        f"/api/v1/finance/matches/{open_match['id']}/review",
        json={"decision": "ACCEPTED", "comment": "Price agreed by phone and confirmed"},
    )
    assert r.status_code == 200
    assert decide(owner, run, expect=409)["code"] == "draft_stale"


def test_who_may_ask_and_when(full_ai, scripted, as_role, open_match, monkeypatch):
    from textileflow import config

    assert draft(as_role("merchandiser"), open_match["id"], expect=403)["code"] == "forbidden"
    matched = as_role("finance.officer").get("/api/v1/finance/matches", params={"status": "MATCHED"}).json()
    assert (
        draft(as_role("finance.officer"), matched["items"][0]["id"], expect=409)["code"]
        == "nothing_to_dispute"
    )
    monkeypatch.setenv("TEXTILEFLOW_MODE", "OFFLINE_DEMO")
    config.get_settings.cache_clear()
    assert draft(as_role("finance.officer"), open_match["id"], expect=503)["code"] == "ai_off"
