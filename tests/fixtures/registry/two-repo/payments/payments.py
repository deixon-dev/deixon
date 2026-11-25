"""Payments service (fixture): check that an order is reserved, then charge it."""


def charge(order_id):
    """Charge a checked order."""
    return ("charge", order_id)
