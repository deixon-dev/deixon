module poolshape_bad
-- Catalogue example: reentrant-resource-shape (meta-pattern 20), BAD model.
-- Same model with one deliberate flaw: the reentrant reset spawns a fresh worker with no bound
-- check and no unique-id check, so the live fleet can exceed its bound and two live workers can
-- share one id.
--
-- Template (catalogue reentrant-resource-shape):
--   assert <NoDuplicateWorker> { all disj w, w': <LiveWorker> | w.<workerId> != w'.<workerId> }
--   assert <BoundedFleet> { #<LiveWorker> <= <Configured> }

sig Worker { workerId: one Int }
sig LiveWorker in Worker {}

let Configured = 3

-- FLAW: no bound and no unique-id fact -- a reentrant reset spawns workers freely.

assert NoDuplicateWorker { all disj a, b: LiveWorker | a.workerId != b.workerId }
assert BoundedFleet { #LiveWorker <= Configured }

run Witness { some LiveWorker } for 5 but 4 Int
check NoDuplicateWorker for 5 but 4 Int
check BoundedFleet for 5 but 4 Int
