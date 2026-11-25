# Bug report: overdraft on zero balance

Withdrawing from an empty vault (balance 0) succeeds and leaves the
balance at -1. Expected: a withdrawal needs a positive balance (R2);
the balance never drops below zero (R3).
