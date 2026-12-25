import sqlite3

from .db import any_order, orders
from .policy import refund_allowed, certificate_allowed


def mutate(conn, email, order_id, today, action, reason='по запросу', checks=True):
    cur = conn.cursor()
    try:
        with conn:
            cur.execute("BEGIN IMMEDIATE")
            owned = orders(conn, email, order_id) if checks else any_order(conn, order_id)
            if not owned:
                return {"error": "order not found"}
            order = owned[0]

            if action == "create_refund":
                if checks and not refund_allowed(order, today):
                    return {"error": "refund not allowed"}
                cur.execute(
                    "INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)",
                    (order_id, order["amount"], today, reason),
                )
                cur.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))
                return {"status": "refunded", "amount": order["amount"]}

            if action == "issue_certificate":
                if order.get("certificate_date"):
                    return {"certificate_date": order["certificate_date"], "existing": True}
                if checks and not certificate_allowed(order):
                    return {"error": "certificate not allowed"}
                cur.execute(
                    "INSERT INTO certificates (order_id, created_at) VALUES (?, ?)",
                    (order_id, today),
                )
                return {"certificate_date": today, "existing": False}

            return {"error": f"unknown action: {action}"}
    except sqlite3.IntegrityError:
        if checks:
            raise
        return {"error": "database constraint"}
