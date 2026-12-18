module poolshape
-- Catalogue example: reentrant-resource-shape (meta-pattern 20), GOOD model.
-- A worker pool: each live worker has a unique id, and the live fleet stays within its
-- configured bound even when a reentrant call re-enters it.
--
-- Template (catalogue reentrant-resource-shape):
--   assert <NoDuplicateWorker> { all disj w, w': <LiveWorker> | w.<workerId> != w'.<workerId> }
--   assert <BoundedFleet> { #<LiveWorker> <= <Configured> }
-- Placeholders: <NoDuplicateWorker> = NoDuplicateWorker, <LiveWorker> = LiveWorker,
--   <workerId> = workerId, <BoundedFleet> = BoundedFleet, <Configured> = Configured.

sig Worker { workerId: one Int }
sig LiveWorker in Worker {}

-- configured bound on the fleet
let Configured = 3

-- the pool's registration table enforces both shape rules at admission time
pred UniqueIds { all disj a, b: LiveWorker | a.workerId != b.workerId }
pred WithinBound { #LiveWorker <= Configured }

-- source: the pool's registration table (an id registry plus a capacity check)
fact RegistrationTable { UniqueIds and WithinBound }

assert NoDuplicateWorker { all disj a, b: LiveWorker | a.workerId != b.workerId }
assert BoundedFleet { #LiveWorker <= Configured }

run Witness { some LiveWorker } for 5 but 4 Int
check NoDuplicateWorker for 5 but 4 Int
check BoundedFleet for 5 but 4 Int
