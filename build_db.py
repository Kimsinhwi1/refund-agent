"""CSV로 시험용 주문 DB를 새로 만든다. 실행: python build_db.py"""
import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).parent
SCHEMA = """
CREATE TABLE products (sku TEXT PRIMARY KEY, product TEXT, color TEXT, size TEXT,
  price INTEGER, stock INTEGER, custom_made INTEGER);
CREATE TABLE orders (order_id TEXT PRIMARY KEY, buyer TEXT, phone_last4 TEXT,
  sku TEXT REFERENCES products(sku), paid INTEGER, delivered_on TEXT, status TEXT,
  custom_agreed INTEGER, evidence TEXT);
CREATE TABLE order_notes (order_id TEXT REFERENCES orders(order_id), type TEXT, value TEXT, text TEXT);
CREATE TABLE actions (id INTEGER PRIMARY KEY, order_id TEXT REFERENCES orders(order_id),
  outcome TEXT, refund_amount INTEGER, shipping_fee INTEGER, target_sku TEXT,
  cancelled INTEGER DEFAULT 0);
CREATE TABLE handoffs (id INTEGER PRIMARY KEY, order_id TEXT REFERENCES orders(order_id),
  verified INTEGER, request TEXT, refused TEXT, answer TEXT);
"""


def build(path):
    """시나리오마다 새 DB에서 시작하도록 기존 파일을 지우고 만든다."""
    if path != ":memory:":
        Path(path).unlink(missing_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)  # 웹 데모는 요청마다 스레드가 바뀐다
    db.executescript(SCHEMA)
    for table in ("products", "orders", "order_notes"):
        with open(ROOT / "data" / f"{table}.csv", encoding="utf-8", newline="") as f:
            header, *rows = csv.reader(f)
        marks = ",".join("?" * len(header))
        db.executemany(f"INSERT INTO {table} ({','.join(header)}) VALUES ({marks})", rows)
    db.commit()
    return db


if __name__ == "__main__":
    build(ROOT / "shop.db").close()
    print("shop.db를 만들었습니다.")
