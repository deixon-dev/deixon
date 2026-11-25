module task_dependencies_bad
-- Catalogue example: relational-properties (meta-pattern 17), BAD model.
-- Same model as good.als with one deliberate flaw: an off-by-one in the endpoint's comparison.
--
-- Template (catalogue relational-properties):
--   assert <Rel>Acyclic { no x: <Sig> | x in x.^<rel> }

sig Task {
  seq_no: one Int,
  dependsOn: set Task
}

fact SeqNoUnique { all disj s, t: Task | s.seq_no != t.seq_no }
-- FLAW: add_dependency compares with <= instead of <, so a task may depend on itself
-- (a one-task cycle, and the scheduler never starts it).
fact DependOnEarlier { all t: Task, d: t.dependsOn | d.seq_no =< t.seq_no }

assert DependsOnAcyclic { no x: Task | x in x.^dependsOn }

run Witness { some t: Task | some t.dependsOn.dependsOn } for 3
check DependsOnAcyclic for 4
