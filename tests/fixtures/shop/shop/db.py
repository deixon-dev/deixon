"""Database access shared by every module."""

import sqlite3

SCHEMA = """
CREATE TABLE stock (sku TEXT PRIMARY KEY, qty INTEGER NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, sku TEXT NOT NULL,
                     status TEXT NOT NULL CHECK (status IN ('new', 'reserved', 'rejected', 'paid')));
CREATE TABLE payments (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
                       amount INTEGER NOT NULL);
CREATE TABLE refunds (id INTEGER PRIMARY KEY, payment_id INTEGER NOT NULL, amount INTEGER NOT NULL,
                      UNIQUE (payment_id));
"""


def connect(path=":memory:"):
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.executescript(SCHEMA)
    return conn
