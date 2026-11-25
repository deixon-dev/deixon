module documents_access_bad
-- Catalogue example: access-control (meta-pattern 4), BAD model.
-- Same model as good.als with one deliberate flaw: the Delete handler has no permission check.
--
-- Template (catalogue access-control):
--   assert NoUnauthorizedAccess {
--     all a: <Access> | a.subject in a.resource.<owners> + <SubjectsGranted>[a.action, a.resource]
--   }

abstract sig Action {}
one sig Read, Edit, Delete extends Action {}

sig Role { grants: Action -> Resource }
sig User { roles: set Role }
sig Resource { owners: some User }

sig Access { subject: one User, action: one Action, resource: one Resource }

fun SubjectsGranted[act: Action, res: Resource]: set User { roles.((grants.res).act) }

-- FLAW: only the Read and Edit handlers check permissions; the Delete handler was written
-- without a guard, so any user can delete any document.
fact HandlerGuards {
  all a: Access & action.(Read + Edit) | a.subject in a.resource.owners or some a.subject.roles & (grants.(a.resource)).(a.action)
}

assert NoUnauthorizedAccess {
  all a: Access | a.subject in a.resource.owners + SubjectsGranted[a.action, a.resource]
}

run Witness { some a: Access | a.action = Delete } for 3
check NoUnauthorizedAccess for 4
