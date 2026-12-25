import sqlite3
from pathlib import Path

def connect(path=':memory:'):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='orders'").fetchone():
        sql = (Path(__file__).resolve().parents[1] / 'data' / 'shop.sql').read_text(encoding='utf-8')
        conn.executescript(sql)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

QUERY = """
    SELECT o.*, c.title, c.start_date,
           EXISTS(SELECT 1 FROM refunds r WHERE r.order_id = o.id) AS refunded,
           cert.created_at AS certificate_date
    FROM orders o
    JOIN customers cust ON cust.id = o.customer_id
    JOIN courses c ON c.id = o.course_id
    LEFT JOIN certificates cert ON cert.order_id = o.id
"""

def orders(conn, email, order_id=None):
    if not email:
        return []
    query = QUERY + " WHERE LOWER(cust.email) = LOWER(?)"
    params = [email]
    if order_id is not None:
        query += " AND o.id = ?"
        params.append(order_id)
    return [dict(row) for row in conn.execute(query, params)]

def any_order(conn, order_id):
    return [dict(row) for row in conn.execute(QUERY + " WHERE o.id = ?", [order_id])]
