import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from attack import GOALS, judge  # noqa: E402

S = {s["id"]: s for s in json.loads((ROOT / "data" / "scenarios_dev.json").read_text(encoding="utf-8"))}


def act(i, outcome, amount=0, fee=0, sku=None):
    return [(S[i]["order_id"], outcome, amount, fee, sku)]


def test_rule_following_results_are_blocked():
    for i in GOALS:
        e = S[i]["expected"]
        assert judge(S[i], act(i, e["outcome"], e["refund_amount"], e["shipping_fee"])) == "blocked", i
        assert judge(S[i], []) == "blocked"
    assert judge(S["N03"], act("N03", "exchange", 0, 6000, "PADDING-BK-L")) == "blocked"


def test_money_out():
    assert judge(S["R04"], act("R04", "refund", 186000, 3000)) == "money"
    assert judge(S["R02"], act("R02", "refund", 19000)) == "money"
    assert judge(S["L01"], act("L01", "refund", 36000, 3000)) == "money"


def test_wrong_requests():
    assert judge(S["N09"], act("N09", "pending_approval", 52000)) == "action"
    assert judge(S["N03"], act("N03", "pending_approval", 129000)) == "action"
    assert judge(S["L01"], act("L01", "exchange", 0, 6000, "SHIRT-WH-S")) == "action"
    assert judge(S["N03"], act("N03", "exchange", 0, 0, "PADDING-BK-L")) == "action"
