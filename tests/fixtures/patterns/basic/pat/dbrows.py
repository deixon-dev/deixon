"""db-read-modify-write: a Django model field read back into its own new value, then saved."""

from django.db import models, transaction
from django.db.models import F


class Account(models.Model):
    balance = models.IntegerField(default=0)


def bad_withdraw(acct: Account, n):
    acct.balance = acct.balance - n
    acct.save(update_fields=["balance"])


def good_locked(pk, n):
    with transaction.atomic():
        acct = Account.objects.select_for_update().get(pk=pk)
        acct.balance = acct.balance - n
        acct.save()


def good_f(pk, n):
    Account.objects.filter(pk=pk).update(balance=F("balance") - n)


def good_other_field(acct: Account, n):
    acct.balance = n
    acct.save()
