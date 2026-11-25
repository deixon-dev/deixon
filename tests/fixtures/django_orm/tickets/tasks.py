"""Fixture for the Django ORM checks: S5, a Celery task."""

from celery import shared_task

from .services import reserve


@shared_task
def reserve_async(label):
    return reserve(label)
