module folders_bad
-- Catalogue example: hierarchy-containment (meta-pattern 19), BAD model.
-- Same model as good.als with one deliberate flaw: move only refuses the trivial self-parent.
--
-- Template (catalogue hierarchy-containment):
--   assert ProperTree { all n: <Node> | lone n.<parent> and n not in n.^<parent> }

sig Folder { parent: lone Folder }
sig Root in Folder {}
sig File { folder: one Folder }

fact RootsHaveNoParent { no Root.parent }
-- FLAW: FolderService.move only checks "target != folder", not "target is not inside the
-- folder's subtree". Moving A into its own child B detaches both from the root and makes a
-- cycle A -> B -> A.
fact NoSelfParent { no f: Folder | f.parent = f }

assert ProperTree { all n: Folder | lone n.parent and n not in n.^parent }

run Witness { some f: Folder | some f.parent.parent and some folder.f } for 4
check ProperTree for 4
