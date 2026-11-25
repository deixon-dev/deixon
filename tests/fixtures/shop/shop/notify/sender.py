"""Customer notices: queued, sent by a background worker, and consumed from the event bus."""

import queue
import threading
import urllib.request

from shop.orders import service as orders

MAX_SEND_ATTEMPTS = 3

_outbox = queue.Queue()


def queue_notice(order_id, what):
    _outbox.put((order_id, what))


def _send(order_id, what, idempotency_key):
    req = urllib.request.Request("http://mail.internal/send", data=f"{order_id}:{what}".encode(),
                                 headers={"Idempotency-Key": idempotency_key})
    for attempt in range(MAX_SEND_ATTEMPTS):
        try:
            return urllib.request.urlopen(req, timeout=2)
        except OSError:
            continue


def _worker():
    while True:
        order_id, what = _outbox.get()
        _send(order_id, what, idempotency_key=f"notice-{order_id}-{what}")


def start():
    threading.Thread(target=_worker, daemon=True).start()


def on_order_paid(msg):
    """Event-bus consumer for order-paid events."""
    order = orders.Order(msg.body["order_id"])
    queue_notice(order.order_id, "paid")
    msg.ack()


def subscribe(bus):
    bus.subscribe("order-paid", on_order_paid)
