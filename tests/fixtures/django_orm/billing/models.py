"""Fixture for the Django ORM checks: S3's choices."""

from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=10, choices=[("new", "New"), ("paid", "Paid")], default="new")
    ticket = models.OneToOneField("tickets.Ticket", on_delete=models.PROTECT)
