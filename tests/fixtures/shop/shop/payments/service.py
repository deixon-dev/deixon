"""Payments: charge an order through the gateway."""

import json
import urllib.request

MAX_ATTEMPTS = 4

_rate_cache = {}


def exchange_rate(currency):
    if currency not in _rate_cache:
        with urllib.request.urlopen(f"http://rates.internal/{currency}", timeout=5) as resp:
            _rate_cache[currency] = json.load(resp)["rate"]
    return _rate_cache[currency]


def charge(conn, order_id, amount):
    row = conn.execute("SELECT status FROM orders WHERE id = ? FOR UPDATE", (order_id,)).fetchone()
    if row is None or row[0] != "reserved":
        return False
    for attempt in range(MAX_ATTEMPTS):
        try:
            urllib.request.urlopen("http://gateway.internal/charge", data=str(amount).encode(), timeout=10)
            break
        except OSError:
            continue
    else:
        return False
    conn.execute("INSERT INTO payments (order_id, amount) VALUES (?, ?)", (order_id, amount))
    conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))
    return True


def refund_order(conn, order_id):
    row = conn.execute("SELECT id, amount FROM payments WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        return False
    conn.execute("INSERT INTO refunds (payment_id, amount) VALUES (?, ?)", (row[0], row[1]))
    return True
