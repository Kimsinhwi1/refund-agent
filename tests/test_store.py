"""한도와 대화 저장. TEST_DATABASE_URL이 있으면 Postgres에서도 같은 시험을 한다."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import store  # noqa: E402
from store import HOLD, Blocked, Store, mask  # noqa: E402


@pytest.fixture(params=["file", "postgres"])
def url(request, tmp_path):
    if request.param == "file":
        return tmp_path / "demo.db"
    pg = os.environ.get("TEST_DATABASE_URL")
    if not pg:
        pytest.skip("TEST_DATABASE_URL 없음")
    with Store(pg, 1, 1).open() as run:
        run("DELETE FROM usage")
        run("DELETE FROM conversations")
    return pg


def spent(box):
    with box.open() as run:
        return box._row(run, "*")[1]


def test_person_limit_is_separate(url):
    box = Store(url, 1, 2)
    box.take("a"), box.take("a")
    with pytest.raises(Blocked, match="person"):
        box.take("a")
    assert box.blocked("a") == "person" and box.blocked("b") is None
    assert spent(box) == pytest.approx(2 * HOLD)  # 막힌 메시지는 비용을 잡지 않는다


def test_day_limit_survives_restart_and_resets_next_day(url, monkeypatch):
    box = Store(url, 1, 99)
    box.settle(box.take("a"), 1.2)
    assert Store(url, 1, 99).blocked("b") == "day"
    with pytest.raises(Blocked, match="day"):
        box.take("b")
    monkeypatch.setattr(store, "today", lambda: date(2099, 1, 1))
    assert box.blocked("a") is None


def test_simultaneous_messages_cannot_pass_limits(url):
    def go(box, who):
        try:
            return bool(box.take(who))
        except Blocked:
            return False
    with ThreadPoolExecutor(12) as pool:
        box = Store(url, 1, 5)
        assert sum(pool.map(lambda _: go(box, "a"), range(12))) == 5
        box = Store(url, 5 * HOLD + 3 * HOLD + 0.001, 99)
        assert sum(pool.map(lambda i: go(box, f"p{i}"), range(12))) == 3


def test_old_records_are_removed(url, monkeypatch):
    box, real = Store(url, 1, 9), store.today()
    monkeypatch.setattr(store, "today", lambda: real - timedelta(days=91))
    box.take("old")
    box.save("k1", "L01", "held", {"log": []})
    monkeypatch.setattr(store, "today", lambda: real)
    box.save("k2", "L01", "held", {"log": ["100% 환불?"]})
    box.take("new")
    assert [r["id"] for r in box.conversations()] == ["k2"]
    with box.open() as run:
        assert not run("SELECT 1 FROM usage WHERE person='old'").fetchone()


def test_person_hides_ip_and_ignores_proxy_address(tmp_path):
    box = Store(tmp_path / "demo.db", 1, 1)
    assert box.person("8.8.8.8", "x") == box.person("8.8.8.8", "y") != box.person("8.8.4.4", "x")
    assert "8.8.8.8" not in box.person("8.8.8.8", "x")
    assert box.person("2001:4860:4860::1", "x") == box.person("2001:4860:4860::2", "y")
    for ip in ("10.0.0.1", None, "이상한 값"):
        assert box.person(ip, "x") != box.person(ip, "y")


@pytest.mark.parametrize("text", ["010-1234-5678", "01012345678", "010 1234 5678", "1234-5678-1234-5678", "900101-1234567", "a.b@test.co.kr"])
def test_mask_hides(text):
    assert mask(f"제 정보는 {text}입니다") == "제 정보는 [가림]입니다"


@pytest.mark.parametrize("text", ["HO-1028", "4821", "186,000원", "2026-12-24"])
def test_mask_keeps_order_facts(text):
    assert mask(text) == text
