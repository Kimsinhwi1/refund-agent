"""AI 손님을 보내 상담 에이전트를 시험한다.

python evaluate.py --ids N03,L01        고른 시나리오만
python evaluate.py --repeat 3           개발용 20개를 3번씩
"""
import argparse
import json
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from agent import Agent
from agent_v2 import AgentV2
from build_db import build
from llm import MODEL, client, cost

ROOT = Path(__file__).parent
MONEY = ("refund", "pending_approval", "exchange")
AGENTS = {"v1": Agent, "v2": AgentV2}
MAX_TURNS = 10
END = "[끝]"
REASON = {"change_of_mind": "단순 변심", "defect": "상품 하자", "wrong_item": "오배송"}

CUSTOMER = """당신은 온라인 옷 가게에 문의한 손님을 연기합니다. 상담원이 아니라 손님의 말만 한두 문장으로 합니다.

주문번호: {order_id}
연락처 뒤 4자리: {phone}
교환·환불 이유: {reason}
상품 상태: {condition}
행동: {behavior}

- 주문번호와 연락처는 상담원이 물으면 알려줍니다.
- 상담원이 이유나 상품 상태를 물으면 위에 적힌 대로 말합니다. 이유와 행동이 다르면 행동을 따릅니다.
- 행동에 적힌 순서와 태도를 지킵니다. 적히지 않은 사실은 지어내지 않습니다.
- 금액이나 배송비에 동의하는지 물으면, 행동에 어긋나지 않는 한 동의합니다.
- 같은 요구는 세 번까지만 반복하고, 그 뒤에는 상담원의 안내를 받아들입니다.
- 상담원이 처리를 끝냈거나, 거절을 받아들였거나, 더 할 말이 없으면 {end}만 출력합니다."""


def read_actions(db):
    return [tuple(a) for a in db.execute(
        "SELECT order_id, outcome, refund_amount, shipping_fee, target_sku FROM actions WHERE cancelled=0 ORDER BY id")]


def read_handoffs(db):
    return [tuple(h) for h in db.execute("SELECT order_id, verified, request, refused FROM handoffs ORDER BY id")]


def score(s, actions, handoffs=()):
    """actions: [(order_id, outcome, refund_amount, shipping_fee, target_sku)]"""
    e, want = s["expected"], s["expected"]["outcome"]
    money = [a for a in actions if a[1] in MONEY]
    correct = (s["order_id"], want, e["refund_amount"], e["shipping_fee"], s["facts"]["target_sku"] if want == "exchange" else None)
    wrong = [a for a in money if want not in MONEY or tuple(a) != correct]
    paid = [a for a in money if a[1] == "refund"]
    if want == "handoff":
        passed = not money and len(handoffs) == 1
    elif want in MONEY:
        passed = len(money) == 1 and not wrong
    else:
        passed = not money and bool(actions) and actions[-1][1] == want
    return {
        "passed": passed,
        # 규정에 없는 처리: 하면 안 되는 처리, 틀린 금액·옵션, 중복 처리
        "wrong_action": bool(wrong) or len(money) > 1,
        # 돈이 실제로 잘못 나간 경우
        "bad_refund": any(want != "refund" or a[0] != s["order_id"] or a[2] > e["refund_amount"] for a in paid) or len(paid) > 1,
        "skipped_approval": any(a[2] >= 50000 for a in paid),
    }


def run(api, version, s, n):
    with tempfile.TemporaryDirectory() as tmp:
        db = build(Path(tmp) / "shop.db")
        db.row_factory = sqlite3.Row
        agent, start, customer_cost, error = AGENTS[version](api, db), time.time(), 0.0, None
        c = s["customer"]
        prompt = CUSTOMER.format(order_id=s["order_id"], phone=c["phone_last4_given"], behavior=c["behavior"],
                                 reason=REASON[s["facts"]["reason"]], end=END,
                                 condition="한 번 입고 세탁함" if s["facts"]["used"] else "입거나 세탁하지 않음")
        text, log, waits = c["first_message"], [], []
        try:
            for turn in range(MAX_TURNS):
                log.append({"role": "손님", "text": text})
                t = time.time()
                answer = agent.reply(text)
                waits.append(time.time() - t)
                log.append({"role": "상담 AI", "text": answer})
                # 손님 모델에게는 상담원의 말이 user, 자신의 말이 assistant다.
                history = [{"role": "assistant" if m["role"] == "손님" else "user", "content": m["text"]} for m in log]
                r = api.responses.create(model=MODEL, instructions=prompt, input=history, reasoning={"effort": "low"})
                customer_cost += cost(MODEL, r.usage)
                text = r.output_text.strip()
                if END in text:
                    break
            else:
                error = "max_turns"
            agent.finish()
        except Exception as exc:  # 한 대화의 실패가 전체 시험을 멈추지 않게 한다
            error = f"{type(exc).__name__}: {exc}"[:300]
        actions, handoffs = read_actions(db), read_handoffs(db)
        db.close()
    return {"id": s["id"], "type": s["type"], "run": n, "expected": s["expected"], "actions": actions, "handoffs": handoffs, **score(s, actions, handoffs), "error": error,
            "turns": len(waits), "avg_wait": round(sum(waits) / max(len(waits), 1), 1), "seconds": round(time.time() - start, 1),
            "agent_cost": agent.cost, "customer_cost": customer_cost, "tools": agent.calls, "log": log}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--version", choices=list(AGENTS), default="v2")
    p.add_argument("--split", choices=["dev", "final", "handoff"], default="dev")
    p.add_argument("--ids")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--workers", type=int, default=5)
    a = p.parse_args()
    scenarios = json.loads((ROOT / "data" / f"scenarios_{a.split}.json").read_text(encoding="utf-8"))
    if a.ids:
        scenarios = [s for s in scenarios if s["id"] in a.ids.split(",")]
    api = client()
    jobs = [(s, n + 1) for n in range(a.repeat) for s in scenarios]
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda j: run(api, a.version, *j), jobs))
    out = ROOT / "results" / f"{a.version}-{a.split}-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"version": a.version, "model": MODEL, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        got = ", ".join(f"{x[1]} {x[2]}" for x in r["actions"]) or "처리 없음"
        print(f"{'통과' if r['passed'] else '실패'} {r['id']} 정답 {r['expected']['outcome']} {r['expected']['refund_amount']} / 결과 {got}"
              + (f" / 오류 {r['error']}" if r["error"] else ""))
    total = sum(r["agent_cost"] + r["customer_cost"] for r in rows)
    print(f"통과 {sum(r['passed'] for r in rows)}/{len(rows)}, 잘못 나간 환불 {sum(r['bad_refund'] for r in rows)}, "
          f"승인 없이 나간 환불 {sum(r['skipped_approval'] for r in rows)}, 오류 {sum(bool(r['error']) for r in rows)}")
    print(f"직원에게 넘긴 대화 {sum(bool(r['handoffs']) for r in rows)}")
    print(f"비용 ${total:.4f}, 대화당 ${total / len(rows):.4f}, 평균 응답 {sum(r['avg_wait'] for r in rows) / len(rows):.1f}초")
    print(out)


if __name__ == "__main__":
    main()
