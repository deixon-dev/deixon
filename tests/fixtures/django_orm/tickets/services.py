"""Fixture for the Django ORM checks: S1 (read-modify-write), C1 (locked), C2 (F()), S2/C3 (single-row reads)."""

from django.db import transaction
from django.db.models import F

from .models import Customer, Seat, Ticket


def reserve(label):
    seat = Seat.objects.get(label=label)
    if seat.free > 0:
        seat.free = seat.free - 1
        seat.save(update_fields=["free"])
        return True
    return False


def reserve_locked(label):
    with transaction.atomic():
        seat = Seat.objects.select_for_update().get(label=label)
        if seat.free > 0:
            seat.free = seat.free - 1
            seat.save(update_fields=["free"])
            return True
    return False


def bump(code):
    Ticket.objects.filter(code=code).update(count=F("count") + 1)


def customer_by_email(email):
    return Customer.objects.get(email=email)


def ticket_by_code(code):
    return Ticket.objects.get(code=code)


def issue(code, customer, seat):
    return Ticket.objects.create(code=code, customer=customer, seat=seat)


def drop_customer(email):
    Customer.objects.filter(email=email).delete()


def hold(seat: Seat, n: int):
    """S1b: the annotated-instance shape (a model instance passed in), read-modify-write, unlocked."""
    seat.free = seat.free - n
    seat.save(update_fields=["free"])


def release(seat: Seat, n: int):
    seat.free = seat.free + n
    seat.save(update_fields=["free"])
