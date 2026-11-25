module folders
-- Catalogue example: hierarchy-containment (meta-pattern 19), GOOD model.
-- A file store: folders nest through a nullable parent_id column; every folder hangs, through
-- its ancestors, from a root folder (one per workspace), and files live in folders.
--
-- Template (catalogue hierarchy-containment):
--   assert ProperTree { all n: <Node> | lone n.<parent> and n not in n.^<parent> }
-- Placeholders: <Node> = Folder, <parent> = parent.
-- Note: parent is a single column, so `lone n.parent` holds by declaration here; the check
-- has teeth through the acyclicity half.

sig Folder { parent: lone Folder }
sig Root in Folder {}
sig File { folder: one Folder }

-- source: a root folder is created with parent_id NULL and cannot be moved
fact RootsHaveNoParent { no Root.parent }
-- source: FolderService.move refuses a target inside the folder's own subtree, and create
-- requires an existing parent, so every folder reaches a root
fact EveryFolderRooted { all f: Folder | some f.*parent & Root }

assert ProperTree { all n: Folder | lone n.parent and n not in n.^parent }

run Witness { some f: Folder | some f.parent.parent and some folder.f } for 4
check ProperTree for 4
