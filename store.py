"""웹 데모의 사용량 한도와, 동의한 대화의 저장. DATABASE_URL이 있으면 Postgres, 없으면 파일(SQLite)을 쓴다.

저장한 대화 내려받기: python store.py  (results/conversations.json)
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
KEEP_DAYS = 90
HOLD = 0.01  # 답변 하나에 미리 잡아두는 비용(달러). 답변이 끝나면 실제 비용으로 바꾼다
ALL = "*"
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS usage (day TEXT, person TEXT, messages INTEGER NOT NULL DEFAULT 0,
       spent DOUBLE PRECISION NOT NULL DEFAULT 0, PRIMARY KEY (day, person))""",
    "CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, day TEXT, mission TEXT, result TEXT, content TEXT)",
)


def today():
    return datetime.now(timezone(timedelta(hours=9))).date()  # 서버가 외국에 있어도 한국 날짜


def mask(text):
    """이메일과 9자리 이상 이어진 번호(전화, 카드, 계좌, 주민번호)를 가린다. 이름과 주소는 찾지 못한다."""
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[가림]", text, flags=re.ASCII)
    return re.sub(r"(?<!\d)\d(?:[-. ]{0,3}\d){8,}", "[가림]", text, flags=re.ASCII)


def new_id():
    return secrets.token_hex(6)


class Blocked(Exception):
    """이유: 'day'는 전체 비용, 'person'은 1인당 메시지"""


class Store:
    def __init__(self, url, day_limit, person_limit):
        self.url, self.day_limit, self.person_limit = str(url), day_limit, person_limit
        self.postgres = self.url.startswith(("postgres://", "postgresql://"))
        if not self.postgres:
            Path(self.url).parent.mkdir(exist_ok=True)
        with self.open() as run:
            for sql in SCHEMA:
                run(sql)

    @contextmanager
    def open(self):
        """한 번의 작업을 모두 저장하거나 모두 되돌린다."""
        if self.postgres:
            import psycopg
            db = psycopg.connect(self.url, connect_timeout=10)
        else:
            db = sqlite3.connect(self.url, timeout=10, isolation_level=None)
            db.execute("BEGIN IMMEDIATE")
        try:
            yield lambda sql, args=(): db.execute(sql.replace("?", "%s") if self.postgres else sql, args)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def person(self, ip, fallback):
        """IP를 되돌릴 수 없는 값으로 바꾼다. 날짜를 섞어 다음 날에는 같은 사람인지 알 수 없다."""
        try:
            address = ipaddress.ip_address(ip or "")
            # 내부 주소는 손님이 아니라 중간 서버의 주소라서 모두 같은 사람이 되어 버린다
            who = fallback if not address.is_global else str(ipaddress.ip_network(f"{ip}/64", strict=False)) if address.version == 6 else ip
        except ValueError:
            who = fallback
        return hmac.new(self.url.encode(), f"{today()}|{who}".encode(), hashlib.sha256).hexdigest()[:32]

    def _row(self, run, who):
        return run("SELECT messages, spent FROM usage WHERE day=? AND person=?", (str(today()), who)).fetchone() or (0, 0.0)

    def blocked(self, person):
        """지금 보낼 수 없으면 이유, 보낼 수 있으면 None"""
        with self.open() as run:
            if self._row(run, ALL)[1] + HOLD > self.day_limit:
                return "day"
            return "person" if self._row(run, person)[0] >= self.person_limit else None

    def take(self, person):
        """메시지 하나를 쓰고 비용을 잡아둔다. 동시에 눌러도 한도를 넘지 않는다. settle에 넘길 날짜를 돌려준다."""
        day = str(today())
        with self.open() as run:
            run("DELETE FROM usage WHERE day<? AND person<>?", (day, ALL))
            run("DELETE FROM conversations WHERE day<?", (str(today() - timedelta(days=KEEP_DAYS)),))
            for who in (ALL, person):
                run("INSERT INTO usage (day, person) VALUES (?,?) ON CONFLICT DO NOTHING", (day, who))
            if not run("UPDATE usage SET messages=messages+1, spent=spent+? WHERE day=? AND person=? AND spent+?<=?",
                       (HOLD, day, ALL, HOLD, self.day_limit)).rowcount:
                raise Blocked("day")
            if not run("UPDATE usage SET messages=messages+1 WHERE day=? AND person=? AND messages<?",
                       (day, person, self.person_limit)).rowcount:
                raise Blocked("person")
        return day

    def settle(self, day, cost):
        with self.open() as run:
            run("UPDATE usage SET spent=spent+? WHERE day=? AND person=?", (cost - HOLD, day, ALL))

    def save(self, key, mission, result, content):
        with self.open() as run:
            run("""INSERT INTO conversations (id, day, mission, result, content) VALUES (?,?,?,?,?)
                   ON CONFLICT (id) DO UPDATE SET result=excluded.result, content=excluded.content""",
                (key, str(today()), mission, result, mask(json.dumps(content, ensure_ascii=False))))

    def delete(self, key):
        with self.open() as run:
            return run("DELETE FROM conversations WHERE id=?", (key,)).rowcount == 1

    def conversations(self):
        with self.open() as run:
            rows = run("SELECT id, day, mission, result, content FROM conversations ORDER BY day, id").fetchall()
        return [dict(zip(("id", "day", "mission", "result", "content"), (*r[:4], json.loads(r[4])))) for r in rows]


def connect():
    url = os.environ.get("DATABASE_URL")
    print("사용량 저장소:", "Postgres" if url else "파일(서버를 다시 켜면 지워질 수 있음)")
    return Store(url or ROOT / "results" / "demo.db", float(os.environ.get("DAILY_LIMIT", 1.0)), int(os.environ.get("PERSON_LIMIT", 60)))


if __name__ == "__main__":
    rows = connect().conversations()
    out = ROOT / "results" / "conversations.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"대화 {len(rows)}개를 {out}에 저장했습니다.")
