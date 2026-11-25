---- MODULE UsersIndex ----
\* @origin agent
EXTENDS Naturals
VARIABLES byId, byName
\* @code acct.users.Users.add
Add == byId' = byId /\ byName' = byName
Init == byId = 0 /\ byName = 0
Next == Add
====
