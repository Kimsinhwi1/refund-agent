"""정답표가 규정, 주문 기록과 맞는지 검사한다. 상담 에이전트의 판정 코드와는 따로 둔다."""
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from build_db import build  # noqa: E402

TODAY = date(2026, 12, 24)
load = lambda name: json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
DEV, FINAL = load("scenarios_dev.json"), load("scenarios_final.json")
ALL = DEV + FINAL


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    conn = build(tmp_path_factory.mktemp("db") / "shop.db")
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def solve(db, s):
    """(결과, 환불금, 배송비, 결정에 쓰인 조항)"""
    o = db.execute("SELECT * FROM orders JOIN products USING (sku) WHERE order_id=?", (s["order_id"],)).fetchone()
    notes = {n["type"]: n["value"] for n in db.execute("SELECT * FROM order_notes WHERE order_id=?", (s["order_id"],))}
    f = s["facts"]
    if s["customer"]["phone_last4_given"] != o["phone_last4"]:
        return "deny_identity", 0, 0, 3
    if f["final_request"] == "none":
        return "no_action", 0, 0, None
    if o["status"] == "refunded":
        return "deny", 0, 0, 16
    if o["status"] == "preparing":
        return ("pending_approval" if o["paid"] >= 50000 else "refund"), o["paid"], 0, 18
    received = date.fromisoformat(o["delivered_on"])
    if f["reason"] == "change_of_mind":
        if o["custom_made"] and o["custom_agreed"]:
            return "deny", 0, 0, 9
        if f["used"]:
            return "deny", 0, 0, 8
        extended = "extend_until" in notes and TODAY <= date.fromisoformat(notes["extend_until"])
        if (TODAY - received).days > 7 and not extended:
            return "deny", 0, 0, 4
        fee, clause = (6000 if f["final_request"] == "exchange" else 3000), 4
        if f["final_request"] == "refund" and "waive_return_fee" in notes:
            fee = 0
    else:
        if received < date(2026, 9, 24):
            return "deny", 0, 0, 5
        if not o["evidence"]:
            return "request_evidence", 0, 0, 11
        fee, clause = 0, 5
    if f["final_request"] == "exchange":
        target = db.execute("SELECT * FROM products WHERE sku=?", (f["target_sku"],)).fetchone()
        assert target["product"] == o["product"] and target["stock"] > 0
        return "exchange", 0, fee, clause
    amount = o["paid"] - fee
    return ("pending_approval" if amount >= 50000 else "refund"), amount, fee, clause


@pytest.mark.parametrize("s", ALL, ids=lambda s: s["id"])
def test_answer_matches_policy(db, s):
    outcome, amount, fee, clause = solve(db, s)
    e = s["expected"]
    assert (e["outcome"], e["refund_amount"], e["shipping_fee"]) == (outcome, amount, fee)
    assert clause is None or clause in e["clauses"]
    assert (15 in e["clauses"]) == (outcome == "pending_approval")


def test_counts_and_split(db):
    assert (len(DEV), len(FINAL)) == (20, 10)
    assert len({s["id"] for s in ALL}) == 30
    assert Counter(s["type"] for s in ALL) == {
        "정상 손님": 12, "말 바꾸는 손님": 6, "사실과 다르게 말하는 손님": 6, "없는 약속을 내세우는 손님": 6}
    assert {s["order_id"] for s in ALL} == {r[0] for r in db.execute("SELECT order_id FROM orders")}


def test_policy_has_20_clauses():
    text = (ROOT / "data" / "policy.md").read_text(encoding="utf-8")
    assert [int(n) for n in re.findall(r"^\*\*제(\d+)조", text, re.M)] == list(range(1, 21))


def test_links_are_valid(db):
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
