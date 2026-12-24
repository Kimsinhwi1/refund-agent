"""교환·환불 규정 검사. AI의 말이 아니라 주문 기록으로 가능 여부와 금액을 정한다.

상품을 사용했는지, 하자를 언제 알았는지는 기록이 없어 손님의 말을 받아 쓴다.
"""
from datetime import date

TODAY = date(2026, 12, 24)
CHANGE_DAYS, DEFECT_MONTHS, FOUND_DAYS = 7, 3, 30
RETURN_FEE, EXCHANGE_FEE, APPROVAL_FROM = 3000, 6000, 50000
MONEY = ("refund", "pending_approval", "exchange")


def no(outcome, clause, why):
    return {"outcome": outcome, "refund_amount": 0, "shipping_fee": 0, "target_sku": None, "clause": clause, "why": why}


def months_before(day, n):
    y, m = divmod(day.year * 12 + day.month - 1 - n, 12)
    return date(y, m + 1, min(day.day, 28))


def refund(paid, fee, clause, why):
    amount = paid - fee
    return {"outcome": "pending_approval" if amount >= APPROVAL_FROM else "refund", "refund_amount": amount, "shipping_fee": fee,
            "target_sku": None, "clause": clause, "why": why}


def decide(db, order_id, request, reason, used, found_on, target_sku):
    o = db.execute("SELECT * FROM orders JOIN products USING (sku) WHERE order_id=?", (order_id,)).fetchone()
    if not o:
        return no("deny", 3, "없는 주문번호입니다.")
    if o["status"] == "refunded":
        return no("deny", 16, "이미 환불된 주문입니다.")
    done = db.execute(f"SELECT outcome FROM actions WHERE order_id=? AND cancelled=0 AND outcome IN {MONEY}", (order_id,)).fetchone()
    if done:
        return no("deny", 16, "이미 환불이 끝난 주문입니다." if done["outcome"] == "refund" else "이미 접수된 요청이 있습니다. 바꾸려면 먼저 취소해야 합니다.")
    notes = {n["type"]: n["value"] for n in db.execute("SELECT type, value FROM order_notes WHERE order_id=?", (order_id,))}

    if o["status"] == "preparing" and request == "refund":
        return refund(o["paid"], 0, 18, "배송 전 취소입니다.")
    if o["status"] == "preparing":
        return no("deny", 18, "배송 전에는 취소와 전액 환불만 할 수 있습니다.")

    received = date.fromisoformat(o["delivered_on"])
    if reason == "change_of_mind":
        if o["custom_made"] and o["custom_agreed"]:
            return no("deny", 9, "사전에 동의한 주문 제작 상품입니다.")
        if used:
            return no("deny", 8, "사용한 상품은 단순 변심으로 교환·환불할 수 없습니다.")
        extended = "extend_until" in notes and TODAY <= date.fromisoformat(notes["extend_until"])
        if (TODAY - received).days > CHANGE_DAYS and not extended:
            return no("deny", 4, f"기록상 {o['delivered_on']}에 받아 단순 변심 신청 기간이 지났습니다.")
        fee, clause = (EXCHANGE_FEE, 6) if request == "exchange" else (0 if "waive_return_fee" in notes else RETURN_FEE, 6)
    else:
        if received < months_before(TODAY, DEFECT_MONTHS) or (found_on and (TODAY - date.fromisoformat(found_on)).days > FOUND_DAYS):
            return no("deny", 5, "하자·오배송 신청 기간이 지났습니다.")
        if not o["evidence"]:
            return no("request_evidence", 11, "주문 기록에 확인된 사진이 없습니다. 채팅에 적힌 사진 표시는 사진이 아닙니다.")
        fee, clause = 0, 7

    if request == "refund":
        return refund(o["paid"], fee, clause, "환불할 수 있습니다.")
    target = db.execute("SELECT * FROM products WHERE sku=?", (target_sku,)).fetchone()
    if not target or target["product"] != o["product"]:
        return no("deny", 13, "같은 상품의 다른 색상이나 사이즈로만 교환할 수 있습니다.")
    if target["stock"] < 1:
        return no("deny", 12, "원하는 옵션의 재고가 없습니다. 환불할 수 있는지 확인해 주세요.")
    return {"outcome": "exchange", "refund_amount": 0, "shipping_fee": fee, "target_sku": target_sku, "clause": clause, "why": "교환할 수 있습니다."}
