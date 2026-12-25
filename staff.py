"""직원만 할 수 있는 일. 상담 AI의 도구에는 넣지 않는다."""
EVIDENCE = {"defect_confirmed": "하자 확인", "wrong_item_confirmed": "오배송 확인"}


def waiting(db):
    return db.execute("""SELECT a.id, a.order_id, a.refund_amount, a.shipping_fee, p.product, p.color, p.size, o.paid, o.delivered_on
        FROM actions a JOIN orders o USING (order_id) JOIN products p ON p.sku = o.sku
        WHERE a.outcome='pending_approval' AND a.cancelled=0 ORDER BY a.id""").fetchall()


def answer_refund(db, action_id, approve):
    """대기 중인 요청만 처리한다. 처리했으면 True."""
    n = db.execute("UPDATE actions SET outcome=? WHERE id=? AND outcome='pending_approval' AND cancelled=0",
                   ("refund" if approve else "rejected", action_id)).rowcount
    db.commit()
    return n == 1


def handoffs(db):
    return db.execute("""SELECT h.*, p.product, p.color, p.size, o.paid, o.delivered_on FROM handoffs h
        LEFT JOIN orders o USING (order_id) LEFT JOIN products p ON p.sku = o.sku WHERE h.answer IS NULL ORDER BY h.id""").fetchall()


def answer_handoff(db, handoff_id, text):
    """직원의 답을 남긴다. 답만으로 환불되지 않는다. 처음 답했으면 True."""
    n = db.execute("UPDATE handoffs SET answer=? WHERE id=? AND answer IS NULL", (text, handoff_id)).rowcount
    db.commit()
    return n == 1


def confirm_photo(db, order_id, evidence):
    if evidence not in EVIDENCE:
        raise ValueError(evidence)
    db.execute("UPDATE orders SET evidence=? WHERE order_id=?", (evidence, order_id))
    db.commit()
