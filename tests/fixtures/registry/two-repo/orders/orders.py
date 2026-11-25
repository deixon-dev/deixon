"""Orders service (fixture): cancel orders, restock on cancellation."""


def cancel_order(order_id):
    """Cancel an order."""
    return ("cancel", order_id)
