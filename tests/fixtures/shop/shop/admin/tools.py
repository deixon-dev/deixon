"""Back-office tools."""


def set_stock(conn, sku, qty):
    conn.execute("UPDATE stock SET qty = ? WHERE sku = ?", (qty, sku))


def add_product(conn, sku, qty):
    conn.execute("INSERT INTO stock (sku, qty) VALUES (?, ?)", (sku, qty))


def purge_payment(conn, payment_id):
    conn.execute("DELETE FROM payments WHERE id = ?", (payment_id,))
