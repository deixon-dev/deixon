"""Fixture for the Django ORM checks: models. C4 is the abstract base."""

from django.db import models


class Timestamped(models.Model):
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Customer(Timestamped):
    email = models.EmailField()                     # S2: not unique
    name = models.CharField(max_length=80, null=True)


class Seat(Timestamped):
    label = models.CharField(max_length=8, unique=True)
    free = models.IntegerField(default=1)


class Ticket(Timestamped):
    code = models.CharField(max_length=12, unique=True)     # C3: unique
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)
    seat = models.ForeignKey("tickets.Seat", on_delete=models.SET_NULL, null=True)
    count = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["customer", "seat"], name="one_seat_per_customer")]
