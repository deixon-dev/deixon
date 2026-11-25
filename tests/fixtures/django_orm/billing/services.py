"""Fixture for the Django ORM checks: S3, a status the choices forbid."""

from .models import Order


def mark_lost(ticket_id):
    Order.objects.filter(ticket_id=ticket_id).update(status="lost")


def mark_paid(order):
    order.status = "paid"
    order.save()
