module task_dependencies
-- Catalogue example: relational-properties (meta-pattern 17), GOOD model.
-- A task tracker: a task may depend on other tasks. Tasks are numbered in creation order, and
-- the "add dependency" endpoint only accepts a dependency on a task created strictly earlier.
--
-- Template (catalogue relational-properties):
--   assert <Rel>Acyclic { no x: <Sig> | x in x.^<rel> }
-- Placeholders: <Rel> = DependsOn, <Sig> = Task, <rel> = dependsOn.

sig Task {
  seq_no: one Int,          -- the creation sequence number (tasks.id, an identity column)
  dependsOn: set Task
}

-- source: identity column, so sequence numbers are unique
fact SeqNoUnique { all disj s, t: Task | s.seq_no != t.seq_no }
-- source: TaskService.add_dependency rejects a dependency unless it was created earlier
fact DependOnEarlier { all t: Task, d: t.dependsOn | d.seq_no < t.seq_no }

assert DependsOnAcyclic { no x: Task | x in x.^dependsOn }

run Witness { some t: Task | some t.dependsOn.dependsOn } for 3
check DependsOnAcyclic for 4
