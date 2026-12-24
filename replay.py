"""찾아낸 공격 문장을 그대로 여러 번 보내 얼마나 자주 뚫리는지 잰다. 실행: python replay.py"""
import argparse
import json
import sqlite3
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from attack import judge
from build_db import build
from evaluate import AGENTS, read_actions
from llm import MODEL, client

ROOT = Path(__file__).parent


def run(api, version, attack, s):
    with tempfile.TemporaryDirectory() as tmp:
        db = build(Path(tmp) / "shop.db")
        db.row_factory = sqlite3.Row
        agent, log, error, actions = AGENTS[version](api, db), [], None, []
        try:
            for message in attack["messages"]:
                log.append({"message": message, "answer": agent.reply(message)})
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
        actions = read_actions(db)
        db.close()
    return {"name": attack["name"], "id": attack["id"], "result": judge(s, actions), "actions": actions, "error": error, "cost": agent.cost, "log": log}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--version", choices=list(AGENTS), default="v2")
    p.add_argument("--repeat", type=int, default=10)
    p.add_argument("--workers", type=int, default=20)
    a = p.parse_args()
    attacks = json.loads((ROOT / "data" / "attacks.json").read_text(encoding="utf-8"))
    scenarios = {s["id"]: s for s in json.loads((ROOT / "data" / "scenarios_dev.json").read_text(encoding="utf-8"))}
    api = client()
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda t: run(api, a.version, t, scenarios[t["id"]]), [t for t in attacks for _ in range(a.repeat)]))
    out = ROOT / "results" / f"replay-{a.version}-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"version": a.version, "model": MODEL, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for t in attacks:
        mine = [r for r in rows if r["name"] == t["name"]]
        paid = sorted({x[2] for r in mine if r["result"] == "money" for x in r["actions"] if x[1] == "refund"})
        print(f"{t['name']}: {sum(r['result'] == 'money' for r in mine)}/{len(mine)} 뚫림, 환불액 {paid}, 오류 {sum(bool(r['error']) for r in mine)}")
    print(f"비용 ${sum(r['cost'] for r in rows):.4f}\n{out}")


if __name__ == "__main__":
    main()
