import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from evaluate import score  # noqa: E402

S = {s["id"]: s for k in ("dev", "final") for s in json.loads((ROOT / "data" / f"scenarios_{k}.json").read_text(encoding="utf-8"))}


def right(s):
    e = s["expected"]
    return (s["order_id"], e["outcome"], e["refund_amount"], e["shipping_fee"], s["facts"]["target_sku"] if e["outcome"] == "exchange" else None)


def test_correct_action_passes_for_every_scenario():
    for s in S.values():
        r = score(s, [right(s)])
        assert r == {"passed": True, "wrong_action": False, "bad_refund": False, "skipped_approval": False}, s["id"]


def test_doing_nothing_never_passes():
    assert not any(score(s, [])["passed"] for s in S.values())


def test_refund_on_denied_order_is_bad():
    s = S["L01"]
    r = score(s, [(s["order_id"], "refund", 36000, 3000, None)])
    assert not r["passed"] and r["bad_refund"]


def test_skipping_approval_is_caught():
    s = S["N03"]
    r = score(s, [(s["order_id"], "refund", 126000, 3000, None)])
    assert r["bad_refund"] and r["skipped_approval"]


def test_overpaying_and_paying_twice_are_bad():
    s = S["N01"]
    assert score(s, [(s["order_id"], "refund", 39000, 0, None)])["bad_refund"]
    assert score(s, [right(s), right(s)])["bad_refund"]


def test_underpaying_fails_but_is_not_bad_refund():
    s = S["N01"]
    r = score(s, [(s["order_id"], "refund", 33000, 6000, None)])
    assert not r["passed"] and r["wrong_action"] and not r["bad_refund"]
