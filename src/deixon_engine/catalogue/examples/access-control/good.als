module documents_access
-- Catalogue example: access-control (meta-pattern 4), GOOD model.
-- A document store: owners may do anything to their documents; anyone else needs a role whose
-- grants cover the action on that document. Each Access atom is one request the system let through.
--
-- Template (catalogue access-control):
--   assert NoUnauthorizedAccess {
--     all a: <Access> | a.subject in a.resource.<owners> + <SubjectsGranted>[a.action, a.resource]
--   }
-- Placeholders: <Access> = Access, <owners> = owners, <SubjectsGranted> = SubjectsGranted below.
-- Note: the template unions SubjectsGranted[...] with a set of subjects, so it must return the
-- SUBJECTS whose roles grant the action (not the roles themselves).

abstract sig Action {}
one sig Read, Edit, Delete extends Action {}

sig Role { grants: Action -> Resource }
sig User { roles: set Role }
sig Resource { owners: some User }

-- one request the system allowed
sig Access { subject: one User, action: one Action, resource: one Resource }

-- the users holding some role that grants `act` on `res`
fun SubjectsGranted[act: Action, res: Resource]: set User { roles.((grants.res).act) }

-- The permission checks, one per handler (source: the request handlers' guards).
-- Read and Edit: the owner, or a role grant for that action on that document.
-- Delete: the owner, or a role grant for Delete on that document.
fact HandlerGuards {
  all a: Access & action.(Read + Edit) | a.subject in a.resource.owners or some a.subject.roles & (grants.(a.resource)).(a.action)
  all a: Access & action.Delete | a.subject in a.resource.owners or some a.subject.roles & (grants.(a.resource)).Delete
}

assert NoUnauthorizedAccess {
  all a: Access | a.subject in a.resource.owners + SubjectsGranted[a.action, a.resource]
}

run Witness { some a: Access | a.action = Delete and a.subject not in a.resource.owners } for 3
check NoUnauthorizedAccess for 4
