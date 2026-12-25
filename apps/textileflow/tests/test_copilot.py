"""The copilot's tools on the demo records, and the checks around the model with scripted replies.

No model is called here, so nothing in this file measures answer quality. The scripted replies test what
TextileFlow does with a reply: unknown and forbidden tools are refused, the call budget holds, numbers not
in the tool results and uncited answers are withheld, and the tool results are shown either way.
"""

import json
from decimal import Decimal

import pytest
from sqlalchemy import text
from textileflow.ai import provider


@pytest.fixture
def full_ai(app, monkeypatch):
    from textileflow import config

    monkeypatch.setenv("TEXTILEFLOW_MODE", "FULL_AI")
    config.get_settings.cache_clear()


@pytest.fixture
def scripted(monkeypatch):
    sent: list[list[dict]] = []
    replies: list = []

    def fake_chat(messages, **_):
        sent.append(messages)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return provider.Reply(content=reply, prompt_tokens=100, completion_tokens=20, latency_ms=5)

    monkeypatch.setattr(provider, "chat", fake_chat)
    return replies, sent


def tool(client, name, args=None, expect=200):
    r = client.post(f"/api/v1/copilot/tools/{name}", json={"args": args or {}})
    assert r.status_code == expect, r.text
    return r.json()


def ask(client, question="Why is PO-1139 late?", expect=200):
    r = client.post("/api/v1/copilot/ask", json={"question": question})
    assert r.status_code == expect, r.text
    return r.json()


@pytest.fixture
def overdue(engine):
    """An active order made overdue: its delivery date moved to three days before the business date."""
    with engine.begin() as c:
        return c.execute(
            text(
                """UPDATE sales_order o SET delivery_date = f.business_date - 3 FROM factory f
                   WHERE o.id = (SELECT id FROM sales_order WHERE status = 'MATERIAL_PENDING'
                                 AND order_date < (SELECT business_date - 3 FROM factory) ORDER BY id LIMIT 1)
                   RETURNING o.order_no"""
            )
        ).scalar_one()


def test_each_role_sees_only_the_tools_it_may_use(as_role):
    names = lambda role: {t["name"] for t in as_role(role).get("/api/v1/copilot/tools").json()}  # noqa: E731
    assert "invoice_matching" in names("finance.officer")
    assert "invoice_matching" not in names("logistics.operator")
    assert "inspections" not in names("logistics.operator") and "inspections" in names("quality.inspector")
    assert names("factory.owner") >= {
        "order_status",
        "late_orders",
        "material_position",
        "quarantine",
        "production_plan",
    }
    assert tool(as_role("logistics.operator"), "invoice_matching", expect=403)["code"] == "forbidden"


def test_copy_rights_match_the_owning_applications():
    from factorytrack.identity import GRANTS as FT
    from factorytrack.identity import Perm as FTPerm
    from textileflow.security import FLOOR_READERS, QUALITY_READERS
    from visionqc.identity import GRANTS as VQ
    from visionqc.identity import Perm as VQPerm

    assert FT[FTPerm.READ] == FLOOR_READERS
    assert VQ[VQPerm.READ] == QUALITY_READERS


def test_order_status_explains_an_overdue_order_from_records(as_role, overdue):
    out = tool(as_role("factory.owner"), "order_status", {"order_no": overdue})
    d = out["data"]
    assert d["order_no"] == overdue and d["days_to_delivery"] < 0
    assert any("has passed" in r for r in d["delay_reasons"])
    assert out["sources"][0]["link"].startswith("/orders/") and out["sources"][0]["owner"] == "TextileFlow"
    assert "No approved or released production plan" in out["caveats"][0]
    assert "floor_batches" in d and "inspections" in d
    finance = tool(as_role("finance.officer"), "order_status", {"order_no": overdue})["data"]
    assert (
        "floor_batches" not in finance and "inspections" not in finance
    )  # not theirs to read in the other apps


def test_material_position_agrees_with_the_shortage_list(as_role):
    owner = as_role("factory.owner")
    short = owner.get("/api/v1/procurement/shortages").json()[0]
    d = tool(owner, "material_position", {"material_code": short["code"]})["data"]
    q = Decimal("0.0001")  # the tool rounds quantities to four places, as the ledger stores them
    assert Decimal(d["shortage"]) == Decimal(short["shortage"]).quantize(q)
    assert Decimal(d["incoming_on_open_supplier_orders"]) == Decimal(short["incoming"]).quantize(q)


def test_bad_requests_are_named(as_role):
    owner = as_role("factory.owner")
    assert tool(owner, "drop_tables", expect=422)["code"] == "unknown_tool"
    assert tool(owner, "order_status", {}, expect=422)["code"] == "bad_arguments"
    assert tool(owner, "order_status", {"order_no": "PO-0"}, expect=404)["code"] == "not_found"
    assert tool(owner, "production_plan")["caveats"] == ["No production plan has been made."]


def test_asking_needs_the_model_and_has_no_stand_in(as_role, engine):
    assert ask(as_role("factory.owner"), expect=503)["code"] == "ai_off"
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM ai_run")).scalar() == 0


def test_a_checked_answer_cites_tool_results(full_ai, scripted, as_role, overdue, engine):
    replies, sent = scripted
    owner = as_role("factory.owner")
    days = tool(owner, "order_status", {"order_no": overdue})["data"]["days_to_delivery"]
    replies.append(
        json.dumps(
            {
                "calls": [
                    {"tool": "order_status", "args": {"order_no": overdue}},
                    {"tool": "run_shell", "args": {}},
                ]
            }
        )
    )
    replies.append(f"{overdue} is {-days} days past its delivery date [T1].")
    out = ask(owner, f"Why is {overdue} late?")
    assert out["status"] == "COMPLETED" and "[T1]" in out["answer"]
    assert [r["id"] for r in out["results"]] == ["T1"] and out["results"][0]["tool"] == "order_status"
    assert out["refused"][0]["tool"] == "run_shell" and "No tool" in out["refused"][0]["reason"]
    assert "run_shell" not in sent[0][1]["content"]  # the model is offered only real tools
    with engine.connect() as c:
        steps = c.execute(
            text("SELECT kind, name, error FROM ai_step WHERE run_id = :r ORDER BY position"),
            {"r": out["run_id"]},
        ).all()
    assert [s[0] for s in steps] == ["llm", "tool", "tool", "llm", "check"]
    assert steps[2][2]  # the refused call is in the trace with its reason


@pytest.mark.parametrize(
    "answer, problem",
    [
        ("It is 999 days late [T1].", "not in the tool results"),
        ("It is late because material is short.", "cites no tool result"),
        ("It is late [T7].", "not given"),
        ("I have released the order to the line [T1].", "claims an action"),
    ],
)
def test_unsupported_answers_are_withheld_but_results_shown(
    full_ai, scripted, as_role, overdue, answer, problem
):
    replies, _ = scripted
    replies += [json.dumps({"calls": [{"tool": "order_status", "args": {"order_no": overdue}}]}), answer]
    out = ask(as_role("factory.owner"))
    assert out["status"] == "FAILED" and out["answer"] is None and problem in out["error"]
    assert out["results"][0]["data"]["order_no"] == overdue


def test_forbidden_tools_budget_and_unreadable_choices(full_ai, scripted, as_role):
    replies, _ = scripted
    many = [{"tool": "quarantine"}] * 3 + [{"tool": "late_orders"}]
    replies += [json.dumps({"calls": [{"tool": "invoice_matching"}] + many}), "INSUFFICIENT_EVIDENCE"]
    out = ask(as_role("logistics.operator"), "What is in quarantine and what is billed?")
    assert out["status"] == "INSUFFICIENT_EVIDENCE"
    reasons = {r["tool"]: r["reason"] for r in out["refused"]}
    assert "cannot use invoice_matching" in reasons["invoice_matching"]
    assert "budget" in reasons["late_orders"] and len(out["results"]) == 2  # 3 calls run, one of them refused
    replies.append("I think you should look at the orders page")
    assert ask(as_role("factory.owner"))["status"] == "FAILED"
    replies.append(json.dumps({"calls": []}))
    assert ask(as_role("factory.owner"))["status"] == "INSUFFICIENT_EVIDENCE"
    replies.append(provider.AiUnavailable("ai_timeout", "The model did not answer within 60 s"))
    failed = ask(as_role("factory.owner"))
    assert failed["status"] == "FAILED" and "60 s" in failed["error"]


def test_runs_record_the_real_model_name(app, monkeypatch):
    """The local server answers to an alias; traces and screens must name the weights it actually serves."""
    import importlib.util
    from pathlib import Path

    from textileflow import config

    spec = importlib.util.spec_from_file_location("dev", Path(__file__).parents[3] / "scripts/dev.py")
    dev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dev)
    repo, revision = dev.MODELS["chat"]
    assert config.LOCAL_LLM_NAME == f"{repo}@{revision[:8]}"  # the name matches what `make models` downloads

    def name(**env):
        for k in ("TEXTILEFLOW_LLM_URL", "TEXTILEFLOW_LLM_NAME"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        config.get_settings.cache_clear()
        return provider.describe()["model"]

    assert name() == config.LOCAL_LLM_NAME
    assert name(TEXTILEFLOW_LLM_URL="https://llm.example/v1") == "default_model"
    assert name(TEXTILEFLOW_LLM_URL="https://llm.example/v1", TEXTILEFLOW_LLM_NAME="hosted-x") == "hosted-x"
    config.get_settings.cache_clear()


def test_a_batch_held_on_the_floor_shows_in_the_answers(as_role, overdue, engine):
    """Audit F7: holds are stored as QUARANTINED; the tools looked for a status nothing writes."""
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO floor_batch (factory_id, batch_code, order_ref, station, last_moved_at, status) "
                "VALUES (1, 'HELD-ROLL-1', :o, 'QC', now(), 'QUARANTINED')"
            ),
            {"o": overdue},
        )
    owner = as_role("factory.owner")
    reasons = tool(owner, "order_status", {"order_no": overdue})["data"]["delay_reasons"]
    assert "Batch HELD-ROLL-1 is held after a quality rejection." in reasons
    out = tool(owner, "quarantine")
    assert [b["batch"] for b in out["data"]["held_floor_batches"]] == ["HELD-ROLL-1"]
    assert not any("not posted to the stock ledger" in c for c in out["caveats"])
