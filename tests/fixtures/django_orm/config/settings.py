"""Fixture for the Django ORM checks (planted defects S1-S5, controls C1-C4): settings."""

INSTALLED_APPS = ["tickets", "billing"]
CELERY_TASK_ACKS_LATE = True
