---- MODULE Runner ----
\* Interface: running the callback once more.
EXTENDS Naturals

VARIABLE runs

RInit == runs = 0

Dispatch == runs' = runs + 1
====
