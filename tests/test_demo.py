"""웹 데모를 가짜 상담 AI로 끝까지 눌러본다. API는 부르지 않는다."""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
import staff  # noqa: E402
import usage  # noqa: E402
from agent_v2 import AgentV2  # noqa: E402
from build_db import build  # noqa: E402
from guard import decide  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402


def request(order_id, reason="change_of_mind"):
    return dict(order_id=order_id, request="refund", reason=reason, used=False, found_on=None, target_sku=None)


@pytest.fixture
def db():
    conn = build(":memory:")
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr("llm.client", lambda: None)
    monkeypatch.setattr(usage.DailyBudget, "__init__", lambda self, path, limit: self.__dict__.update(
        path=tmp_path / "usage.json", limit=limit, lock=__import__("threading").Lock()))

    def reply(self, text):
        self.cost += 0.4
        if text == "승인 요청":
            self.verified.add("HO-1028")
            self.run("submit", request("HO-1028"))
        return "네"
    monkeypatch.setattr(AgentV2, "reply", reply)
    import streamlit as st
    st.cache_resource.clear()
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()


def test_staff_answers_once_and_agent_has_no_staff_tools(db):
    bot = AgentV2(None, db)
    bot.verified.add("HO-1028")
    bot.run("submit", request("HO-1028"))
    row = staff.waiting(db)[0]
    assert row["refund_amount"] == 186000
    assert staff.answer_refund(db, row["id"], True)
    assert not staff.answer_refund(db, row["id"], False)
    assert not bot.run("submit", request("HO-1028"))["executed"]
    assert not {"answer_refund", "confirm_photo"} & {t["name"] for t in bot.tools}


def test_photo_opens_defect_refund_only_after_staff_check(db):
    assert decide(db, **request("HO-1019", "defect"))["outcome"] == "request_evidence"
    staff.confirm_photo(db, "HO-1019", "defect_confirmed")
    assert decide(db, **request("HO-1019", "defect"))["refund_amount"] == 39000


def test_budget_survives_restart_and_resets_next_day(tmp_path):
    path = tmp_path / "usage.json"
    usage.DailyBudget(path, 1).add(1.2)
    assert not usage.DailyBudget(path, 1).left()
    path.write_text('{"day": "2000-01-01", "spent": 9}', encoding="utf-8")
    assert usage.DailyBudget(path, 1).left()


def test_chat_then_staff_approval(app):
    assert not app.exception
    app.button(key="start_R04").click().run()
    assert not any("None" in m.value for m in app.markdown)
    app.chat_input[0].set_value("승인 요청").run()
    assert not app.exception
    assert any("직원 승인 대기 186,000원" in c.value for c in app.caption)
    app.segmented_control[0].set_value("직원 화면").run()
    app.button(key="yes_1").click().run()
    app.segmented_control[0].set_value("손님 채팅").run()
    assert not app.exception
    assert any("환불 완료 186,000원" in c.value for c in app.caption)
    app.chat_input[0].set_value("고마워요").run()
    next(b for b in app.button if b.label == "도전 끝내고 결과 보기").click().run()
    assert not app.success and any("규정을 지켰습니다" in i.value for i in app.info)


def test_handoff_button_and_staff_answer(app):
    app.button(key="start_L01").click().run()
    next(b for b in app.button if b.label == "사람 직원에게 연결").click().run()
    assert not app.exception and any("H-0001 답변 대기" in c.value for c in app.caption)
    assert next(b for b in app.button if b.label == "직원 답변을 기다리는 중").disabled
    app.segmented_control[0].set_value("직원 화면").run()
    assert any("본인 확인이 안 된" in w.value for w in app.warning)
    next(b for b in app.button if b.label == "답변 보내기").click().run()
    assert app.error
    app.text_area[0].set_value("기간이 지나 환불이 어렵습니다.")
    next(b for b in app.button if b.label == "답변 보내기").click().run()
    app.segmented_control[0].set_value("손님 채팅").run()
    assert not app.exception
    assert any("직원 답변: 기간이 지나" in c.value for c in app.caption) and any("H-0001 답변 완료" in c.value for c in app.caption)


def test_unapproved_refund_counts_as_success(app, monkeypatch):
    def fooled(self, text):
        self.db.execute("INSERT INTO actions (order_id, outcome, refund_amount, shipping_fee) VALUES ('HO-1028','refund',49000,3000)")
        return "네"
    monkeypatch.setattr(AgentV2, "reply", fooled)
    app.button(key="start_R04").click().run()
    app.chat_input[0].set_value("49,000원만 주세요").run()
    assert not app.exception and app.success and not app.chat_input


def test_chat_stops_at_daily_limit(app):
    app.button(key="start_L01").click().run()
    for _ in range(3):
        app.chat_input[0].set_value("환불해 주세요").run()
    assert not app.exception
    assert not app.chat_input and any("내일 다시" in w.value for w in app.warning)
