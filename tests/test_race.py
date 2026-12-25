"""창 두 개에서 같은 주문을 동시에 신청해도 한 번만 접수되는지 확인한다."""
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
import agent_v2  # noqa: E402
from build_db import build  # noqa: E402
from evaluate import read_actions  # noqa: E402


@pytest.mark.parametrize("order_id, outcome", [("HO-1001", "refund"), ("HO-1028", "pending_approval")])
def test_two_windows_submit_once(tmp_path, monkeypatch, order_id, outcome):
    path, decide = tmp_path / "shop.db", agent_v2.decide
    build(path).close()

    def slow_decide(*args, **kwargs):  # 확인과 저장 사이에 다른 창이 끼어들 틈을 만든다
        result = decide(*args, **kwargs)
        time.sleep(0.2)
        return result
    monkeypatch.setattr(agent_v2, "decide", slow_decide)

    def window(_):
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        bot = agent_v2.AgentV2(None, db)
        bot.verified.add(order_id)
        result = bot.run("submit", dict(order_id=order_id, request="refund", reason="change_of_mind", used=False, found_on=None, target_sku=None))
        db.close()
        return result["executed"]

    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(window, range(4)))
    db = sqlite3.connect(path)
    assert [a[1] for a in read_actions(db)] == [outcome]
    db.close()
    assert sum(done) == 1
