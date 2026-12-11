/-
dx-lean-extract (spike D1): a dxfacts_raw-flavored JSON document for a Lean
package, from its elaborated environment (`importModules`) plus a syntax
pass over its sources for declaration positions.

  extract <pkgSrcDir> [--prefix <pfx>] [--local-only] [--target-lib <dir>] <module>...

With `--prefix`, only constants under it are emitted. With `--target-lib`
(repeatable), only constants whose olean resolves under one of the dirs
are emitted (the package's own modules; a constant with no module index
is kept and counted). With `--local-only`, declarations without a source
position in the walked sources are dropped as well (generated code).

`LEAN_PATH` must cover the target's `.lake/build/lib` (oleans) and the
toolchain's `lib/lean`. With `--prefix`, only constants under it are
emitted (the rest of the environment is counted, never merged); without
it, every constant is emitted.

Option D step 2: the document carries `source_hashes` (per source file,
`%016x` of Lean's `ByteArray` hash of the bytes read, which
`index.lean_hash.source_hash_int` recomputes) and
`provenance: {"reader": "lean-extract"}`. Ingestion refuses an export whose
module set or hashes disagree with the tree, so a stale export is never read
as fresh. `dxfacts_raw` stays 1: the keys are additive and an export without
`source_hashes` refuses by shape.

v1 limitations (counted in `stats`, fixed text in `limits`, never silent):
- call/access/start rows are declaration-granular (elaborated terms carry
  no spans); every row of one declaration shares its start line.
- a ref's identity (`state`) is the s-expression of the ref argument: same
  spelling aliases, different spellings (or different refs, same name) do not.
- private declarations (`_private.*`), recursors and quotients are skipped
  and counted.
- `native_decide` is a line-based word scan (isolated parsing sees
  builtins only — operator and tactic extensions do not deserialize into
  an `importModules` environment's parser tables in this toolchain, so
  expression tokens in error regions are unreliable), a heuristic.
- proof-term edges are included (runtime erasure is not modeled), so the
  call graph over-approximates what runs.
-/

import Lean

open Lean System

structure DeclPos where
  file : String
  startLine : Nat
  endLine : Nat
  deriving Inhabited

-- JSON (hand-rolled: deterministic bytes, sorted by the caller) --------------

def hexDigit (n : Nat) : Char :=
  if n < 10 then Char.ofNat (48 + n) else Char.ofNat (87 + n)

def jsonEscape (c : Char) : String :=
  match c with
  | '"' => "\\\""
  | '\\' => "\\\\"
  | '\n' => "\\n"
  | '\r' => "\\r"
  | '\t' => "\\t"
  | _ =>
    let n := c.toNat
    if n < 0x20 then
      "\\u00" ++ String.ofList [hexDigit (n / 16), hexDigit (n % 16)]
    else
      "".push c

def jstr (s : String) : String :=
  "\"" ++ String.join (s.toList.map jsonEscape) ++ "\""

def jobj (fs : List (String × String)) : String :=
  "{" ++ String.intercalate "," (fs.map fun (k, v) => jstr k ++ ":" ++ v) ++ "}"

def jarr (xs : List String) : String :=
  "[" ++ String.intercalate "," xs ++ "]"

def jbool : Bool → String
  | true => "true"
  | false => "false"

/-- A 64-bit hash as `%016x`: the spelling `index.lean_hash.source_hash_int` is compared
against (`source_hashes` in the emitted document). -/
def hex16 (h : UInt64) : String :=
  let s := String.ofList (Nat.toDigits 16 h.toNat)
  String.ofList (List.replicate (16 - s.length) '0') ++ s

/-- Stream an array (giant `intercalate` joins are quadratic; rows stream). -/
def writeArr (out : IO.FS.Stream) (xs : Array String) : IO Unit := do
  out.putStr "["
  for i in [:xs.size] do
    if i > 0 then out.putStr ","
    out.putStr xs[i]!
  out.putStr "]"

-- S-expressions (deterministic, span-free) ------------------------------------

partial def levelSx : Level → String
  | .zero => "Z"
  | .succ u => s!"S({levelSx u})"
  | .max u v => s!"MAX({levelSx u} {levelSx v})"
  | .imax u v => s!"IMAX({levelSx u} {levelSx v})"
  | .param n => s!"P({n.toString})"
  | .mvar id => s!"M({id.name.toString})"

/-- Object address as a traversal key: elaborated terms are alive for the
whole walk (all reachable from the root), and the runtime does not move
them, so an address identifies its object exactly. -/
def exprKey (e : Expr) : Nat :=
  unsafe (ptrAddrUnsafe e).toNat

/-- A binder stack's identity: same object, same names (stacks are alive for
the whole walk and the runtime does not move them, as for `exprKey`). Two
stacks with equal names but different objects miss: redoing work, never
wrong rows (row emission dedups downstream). -/
def ctxKey (ctx : List Name) : Nat :=
  unsafe (ptrAddrUnsafe ctx).toNat

/-- Already-visited check for compound nodes (atoms bypass it: leaves cost
nothing, and sharing them would corrupt output). Keyed by node and binder
stack: `shareCommon` gives structurally-equal subterms one object, so the
same node recurs under different binders with different spellings. -/
def memoHit (e : Expr) (ctx : List Name) (seen : Std.HashSet (Nat × Nat))
    : Bool × Std.HashSet (Nat × Nat) :=
  let p := (exprKey e, ctxKey ctx)
  if seen.contains p then (true, seen) else (false, seen.insert p)

/-- `ctx` is the binder stack, innermost first: `BVAR(i)` resolves to `ctx[i]?`.
Caller passes `[]` at a declaration's top level; traversals extend it.
Visited-set guarded (see above); a node revisited under the same binder
stack renders `<shared>`, so output stays linear and deterministic. -/
partial def exprSxGo
    : Expr → List Name → Std.HashSet (Nat × Nat) → String × Std.HashSet (Nat × Nat)
  | e, ctx, seen =>
    match e with
    | .bvar i =>
      match ctx[i]? with
      | some n => (s!"VAR({n.toString})", seen)
      | none => (s!"BVAR({i})", seen)
    | .fvar id => (s!"FVAR({id.name.toString})", seen)
    | .mvar id => (s!"MVAR({id.name.toString})", seen)
    | .sort u => (s!"SORT({levelSx u})", seen)
    | .const n _ => (s!"CONST({n.toString})", seen)
    | .lit (.natVal n) => (s!"LITN({n})", seen)
    | .lit (.strVal s) => (s!"LITS({s})", seen)
    | _ =>
      let (hit, seen) := memoHit e ctx seen
      if hit then ("<shared>", seen)
      else
        match e with
        | .app f a =>
          let (fs, seen) := exprSxGo f ctx seen
          let (as, seen) := exprSxGo a ctx seen
          (s!"APP({fs} {as})", seen)
        | .lam n t b _ =>
          let (ts, seen) := exprSxGo t ctx seen
          let (bs, seen) := exprSxGo b (n :: ctx) seen
          (s!"LAM({n.toString} {ts} {bs})", seen)
        | .forallE n t b _ =>
          let (ts, seen) := exprSxGo t ctx seen
          let (bs, seen) := exprSxGo b (n :: ctx) seen
          (s!"PI({n.toString} {ts} {bs})", seen)
        | .letE n t v b _ =>
          let (ts, seen) := exprSxGo t ctx seen
          let (vs, seen) := exprSxGo v ctx seen
          let (bs, seen) := exprSxGo b (n :: ctx) seen
          (s!"LET({n.toString} {ts} {vs} {bs})", seen)
        | .mdata _ e => exprSxGo e ctx seen
        | .proj _ i e =>
          let (es, seen) := exprSxGo e ctx seen
          (s!"PROJ({i} {es})", seen)
        | other => (s!"ATOM({exprSxAtom other})", seen)
  where
    exprSxAtom : Expr → String
      | .bvar i => s!"BVAR({i})"
      | .fvar id => s!"FVAR({id.name.toString})"
      | .mvar id => s!"MVAR({id.name.toString})"
      | .sort u => s!"SORT({levelSx u})"
      | .const n _ => s!"CONST({n.toString})"
      | .lit (.natVal n) => s!"LITN({n})"
      | .lit (.strVal s) => s!"LITS({s})"
      | _ => "<unreachable>"

def exprSx (e : Expr) (ctx : List Name) : String :=
  (exprSxGo e ctx {}).1

def exprSxTop (e : Expr) : String :=
  exprSx e []

-- Constant collection and application hits ------------------------------------

def hasSuffix (n : Name) (table : List String) : Bool :=
  table.any fun suf => n.toString.endsWith suf

def refReadSuffixes : List String := [".Ref.get", ".Ref.ptrEq"]
def refWriteSuffixes : List String :=
  [".Ref.set", ".Ref.swap", ".Ref.take", ".Ref.put", ".Ref.modify",
   ".Ref.modifyGet", ".Ref.modifyUnsafe", ".Ref.modifyGetUnsafe"]
def taskSuffixes : List String := ["Task.spawn", ".asTask"]
/-- Task joins, matched exactly (not by suffix: a join asserts blocking, so a
user `Foo.Task.get` must never match). `Task.get` blocks the current thread
until the task finishes (Init/Core.lean); `IO.wait`/`IO.waitAny`/`IO.waitAny'`
are the `BaseIO` spellings (Init/System/IO.lean). All elaborate to const
applications (probed on the 4.36 toolchain: `t.get` is `Task.get` apps, no
`.proj` node). -/
def isJoinOp (n : Name) : Bool :=
  n == `Task.get || n == `IO.wait || n == `IO.waitAny || n == `IO.waitAny'

/-- All term traversals below are visited-set guarded: elaborated terms are
DAGs with aggressive sharing, and naive tree recursion is exponential on
them (whole-env runs never finish). Pointer identity (`ExprPtr`) is exact
for skipping: same object, same result. -/
partial def collectConstsGo
    : Expr → Array Name → Std.HashSet Nat → Array Name × Std.HashSet Nat
  | e, acc, seen =>
    let p := exprKey e
    if seen.contains p then (acc, seen)
    else
      let seen := seen.insert p
      match e with
      | .const n _ => (acc.push n, seen)
      | .app f a =>
        let (acc, seen) := collectConstsGo f acc seen
        collectConstsGo a acc seen
      | .lam _ t b _ =>
        let (acc, seen) := collectConstsGo t acc seen
        collectConstsGo b acc seen
      | .forallE _ t b _ =>
        let (acc, seen) := collectConstsGo t acc seen
        collectConstsGo b acc seen
      | .letE _ t v b _ =>
        let (acc, seen) := collectConstsGo t acc seen
        let (acc, seen) := collectConstsGo v acc seen
        collectConstsGo b acc seen
      | .mdata _ e => collectConstsGo e acc seen
      | .proj _ _ e => collectConstsGo e acc seen
      | _ => (acc, seen)

def collectConsts (e : Expr) : Array Name :=
  (collectConstsGo e #[] {}).1

/-- One application hit: the operator, its raw arguments and the use-site
binder context. Only ref/task operators are recorded (formatting every
argument of every node is quadratic in term depth and explodes on
compiler-generated terms); the selected argument's s-expression is built
lazily at extraction, resolving `BVAR(i)` against `ctx` so `r` reads
`VAR(r)` in every declaration. -/
structure OpHit where
  op : Name
  args : Array Expr
  ctx : List Name
  deriving Inhabited

def isOpApp (n : Name) : Bool :=
  hasSuffix n refReadSuffixes || hasSuffix n refWriteSuffixes || hasSuffix n taskSuffixes ||
    isJoinOp n

/-- Every ref/task application node once per use-site binder stack,
visited-set guarded (see above). The stack joins the key because
`shareCommon` gives structurally-equal subterms one object: without it
the second use-site of a shared node is skipped and its rows are lost
(`a` outer and `b` inner read as one `BVAR 1` object). Same key means
same rows, so a skip loses nothing. -/
partial def findAppsGo (e : Expr) (record : Bool) (ctx : List Name)
    (acc : Array OpHit) (seen : Std.HashSet (Nat × Bool × Nat))
    : Array OpHit × Std.HashSet (Nat × Bool × Nat) :=
  let p := (exprKey e, record, ctxKey ctx)
  if seen.contains p then (acc, seen)
  else
    let seen := seen.insert p
    match e with
    | .app f a =>
      let whole := Expr.app f a
      let acc := if record then
        match whole.getAppFn with
        | .const n _ =>
          if isOpApp n then acc.push ⟨n, whole.getAppArgs, ctx⟩ else acc
        | _ => acc
        else acc
      let (acc, seen) := findAppsGo f false ctx acc seen
      findAppsGo a true ctx acc seen
    | .lam n t b _ =>
      let (acc, seen) := findAppsGo t true ctx acc seen
      findAppsGo b true (n :: ctx) acc seen
    | .forallE n t b _ =>
      let (acc, seen) := findAppsGo t true ctx acc seen
      findAppsGo b true (n :: ctx) acc seen
    | .letE n t v b _ =>
      let (acc, seen) := findAppsGo t true ctx acc seen
      let (acc, seen) := findAppsGo v true ctx acc seen
      findAppsGo b true (n :: ctx) acc seen
    | .mdata _ e => findAppsGo e true ctx acc seen
    | .proj _ _ e => findAppsGo e true ctx acc seen
    | _ => (acc, seen)

partial def findApps (e : Expr) : Array OpHit :=
  (findAppsGo e true [] #[] {}).1

/-- Index of the first explicit argument in a saturated application: leading
non-explicit binders of the operator's type are instantiated first. -/
def firstExplicitIdx (opType : Expr) : Nat :=
  let rec go : Expr → Nat → Nat
    | .forallE _ _ b bi, n => if bi.isExplicit then n else go b (n + 1)
    | _, n => n
  go opType 0

-- Syntax pass: declaration positions, imports, native_decide ------------------

/-- All ident atoms under a node. -/
partial def identsOf (stx : Syntax) : Array Name :=
  if stx.isIdent then #[stx.getId]
  else stx.getArgs.foldl (fun a c => a ++ identsOf c) #[]

/-- Whether any atom under a node is `s` (`partial` is a keyword: it can be
neither a variable nor a tactic name, and strings/comments are not atoms). -/
partial def hasAtom (stx : Syntax) (s : String) : Bool :=
  if stx.isAtom then stx.getAtomVal == s
  else stx.getArgs.any (hasAtom · s)

/-- Declaration-leading keywords: a command's span starts at the first of
these, so leading doc comments and attributes are excluded (Go/Java
`start` is the declaration line too). -/
def declKeywords : List String :=
  ["def", "theorem", "axiom", "inductive", "structure", "class",
   "abbrev", "opaque", "instance", "example"]

/-- First declaration keyword atom under a node, if any. -/
partial def firstDeclKeyword : Syntax → Option Syntax
  | stx =>
    if stx.isAtom && declKeywords.contains stx.getAtomVal then some stx
    else stx.getArgs.findSome? firstDeclKeyword

/-- Keywords that declare a named constant (`example` excluded: anonymous). -/
def nameKeywords : List String :=
  declKeywords.filter (· != "example")

/-- Keyword/ident tokens in source order: `(true, _)` for declaration
keywords, `(false, n)` for idents. -/
partial def tokList (stx : Syntax) : Array (Bool × Name) :=
  if stx.isAtom then
    if nameKeywords.contains stx.getAtomVal then #[(true, .anonymous)] else #[]
  else if stx.isIdent then #[(false, stx.getId)]
  else stx.getArgs.foldl (fun a c => a ++ tokList c) #[]

/-- Declared names of a command: the first ident after each declaration
keyword (mutual blocks yield each inner definition). Short, as written;
the caller qualifies with the namespace stack. -/
def declNamesOf (stx : Syntax) : Array Name :=
  let toks := tokList stx |>.toList
  let rec go : List (Bool × Name) → Bool → Array Name → Array Name
    | [], _, acc => acc
    | (true, _) :: rest, _, acc => go rest true acc
    | (false, n) :: rest, true, acc => go rest false (acc.push n)
    | (false, _) :: rest, false, acc => go rest false acc
  go toks false #[]

/-- Atoms in source order (namespace/end tracking reads the first). -/
partial def atomsOf (stx : Syntax) : Array String :=
  if stx.isAtom then #[stx.getAtomVal]
  else stx.getArgs.foldl (fun a c => a ++ atomsOf c) #[]

/-- One file's top-level commands, parsed without elaboration. -/
def parseFile (env : Environment) (content fileName : String) : Array Syntax :=
  let ictx := Parser.mkInputContext content fileName
  let pmctx : Parser.ParserModuleContext :=
    { env, options := {}, currNamespace := .anonymous, openDecls := [] }
  let rec loop (st : Parser.ModuleParserState) : Nat → Array Syntax → Array Syntax
    | 0, acc => acc
    | n + 1, acc =>
      if ictx.atEnd st.pos then acc
      else
        let (cmd, st', _) := Parser.parseCommand ictx pmctx st {}
        if st'.pos == st.pos then acc.push cmd
        else loop st' n (acc.push cmd)
  loop {} 100000 #[]

/-- The Lake packages dir, relative, exactly as `index.lean._packages_dir` reads it:
from `lake-manifest.json`, else `.lake/packages`; absolute and parent-relative values
fall back to the default. Anything unreadable or unparseable falls back the same way,
so a broken manifest cannot make one walk prune what the other reads. -/
def packagesDirOf (root : System.FilePath) : IO String := do
  let default := ".lake/packages"
  let raw ← try
      let text ← IO.FS.readFile (root / "lake-manifest.json")
      match Lean.Json.parse text with
      | .ok j => pure ((j.getObjValAs? String "packagesDir").toOption.getD "")
      | .error _ => pure ""
    catch _ => pure ""
  let mut pkg := raw.replace "\\" "/"
  while pkg.endsWith "/" do
    pkg := (pkg.take (pkg.length - 1)).toString
  if pkg.isEmpty || pkg.startsWith "/" || pkg.startsWith "../" then return default
  return pkg

/-- Recursively list `.lean` files under a dir, by the same walk `index.lean._modules` makes:
dot *directories* and the manifest's packages dir are pruned (dependencies and build outputs
are never read as project code), the lakefile is skipped, and dot-*file* names are kept.
Dot segments are judged on the `dir`-relative path, so absolute paths under dotted homes
(`~/.elan/...`) do not filter everything out. Both walks must agree or every ingestion
refuses; `tests/test_lean_ingest.py` pins the agreement. -/
def leanFiles (dir : System.FilePath) : IO (Array System.FilePath) := do
  let pkgs ← packagesDirOf dir
  let base0 := dir.toString
  let base := if base0.endsWith "/" then (base0.take (base0.length - 1)).toString else base0
  let all ← dir.walkDir
  return all.filter fun p =>
    let s := p.toString
    let rel := if s.startsWith (base ++ "/") then (s.drop (base.length + 1)).toString else s
    let segs := rel.splitOn "/"
    let dirSegs := if segs.length > 1 then segs.take (segs.length - 1) else []
    s.endsWith ".lean" && p.fileName != some "lakefile.lean" &&
      !(dirSegs.any fun g => g.startsWith "." && g.length > 1) &&
      !(rel == pkgs || rel.startsWith (pkgs ++ "/"))

structure FileFacts where
  rel : String
  content : String
  imports : Array String
  deriving Inhabited

-- Environment walk + trust analysis -------------------------------------------

structure DeclRec where
  name : Name
  kind : String
  safety : String
  typeSx : String
  refs : Array Name
  deriving Inhabited

def constKind : ConstantInfo → Option String
  | .defnInfo _ => some "def"
  | .thmInfo _ => some "theorem"
  | .axiomInfo _ => some "axiom"
  | .opaqueInfo _ => some "opaque"
  | .inductInfo _ => some "inductive"
  | .ctorInfo _ => some "constructor"
  | _ => none

def safetyOf : ConstantInfo → String
  | .defnInfo v =>
    match v.safety with
    | .safe => "safe" | .unsafe => "unsafe" | .partial => "partial"
  | _ => ""

def underPrefix (pfx : String) (n : Name) : Bool :=
  if pfx == "" then true
  else
    let s := n.toString
    s == pfx || s.startsWith (pfx ++ ".")

def isPrivateConst (n : Name) : Bool :=
  n.toString.startsWith "_private."

def sortNames (xs : Array Name) : Array Name :=
  xs.qsort (fun a b => a.toString < b.toString)

def dedupNames (xs : Array Name) : Array Name :=
  let s := sortNames xs
  s.foldl (fun (acc : Array Name) n =>
    if acc.isEmpty || acc.back! != n then acc.push n else acc) #[]

def declRefs (cinfo : ConstantInfo) : Array Name :=
  let t := collectConsts cinfo.type
  match cinfo.value? (allowOpaque := true) with
  | some v => dedupNames (t ++ collectConsts v)
  | none => dedupNames t

def mkDeclRec (cinfo : ConstantInfo) : Option DeclRec :=
  match constKind cinfo with
  | none => none
  | some kind => some
    { name := cinfo.name, kind, safety := safetyOf cinfo
      typeSx := exprSxTop cinfo.type, refs := declRefs cinfo }

/-- Transitive closure over project edges by BFS on reversed edges
(`Std.HashSet` membership: linear total, Init-scale safe). -/
def closeSeeds (edges : Array (Name × Array Name)) (seeds : Array Name)
    : Array Name := Id.run do
  let mut rev : Std.HashMap Name (Array Name) := {}
  for (src, dsts) in edges do
    for d in dsts do
      rev := rev.insert d (((rev.get? d).getD #[]).push src)
  let mut known : Std.HashSet Name := {}
  let mut work := seeds.toList
  for s in seeds do known := known.insert s
  while !work.isEmpty do
    match work with
    | [] => break
    | n :: rest =>
      work := rest
      for u in (rev.get? n).getD #[] do
        if !known.contains u then
          known := known.insert u
          work := u :: work
  let mut out := #[]
  for (src, _) in edges do
    if known.contains src then out := out.push src
  return dedupNames out

/-- Per-declaration transitive axioms by fixpoint over explicit sets. Each
iteration is O(edges); sets stay tiny (a declaration depends on few
axioms). Returns the users plus whether the iteration cap was hit. -/
def transAxioms (edges : Array (Name × Array Name))
    (direct : Name → Array Name) : Array (Name × Array Name) × Bool := Id.run do
  let mut ax : Std.HashMap Name (Array Name) := {}
  for (src, _) in edges do
    ax := ax.insert src (direct src)
  let mut converged := false
  for _ in [:100000] do
    let mut changed := false
    for (src, dsts) in edges do
      let mut cur := (ax.get? src).getD #[]
      let before := cur.size
      for d in dsts do
        for a in (ax.get? d).getD #[] do
          if !(cur.contains a) then cur := cur.push a
      if cur.size != before then
        changed := true
        ax := ax.insert src cur
    if !changed then
      converged := true
      break
  let capped := !converged
  let mut out := #[]
  for (src, _) in edges do
    let us := dedupNames ((ax.get? src).getD #[])
    if !us.isEmpty then out := out.push (src, us)
  return (out, capped)

structure ExternRow where
  decl : String
  backend : String
  kind : String
  sym : Option String
  arity : Nat
  params : Array String
  result : String
  hasInstances : Bool
  deriving Inhabited

/-- Explicit-binder types + result + instance-binder presence of a type. -/
def explicitTelescope (ty : Expr) : Array Expr × Expr × Bool :=
  let rec go : Expr → Array Expr → Bool → Array Expr × Expr × Bool
    | .forallE _ t b bi, acc, inst =>
      let inst := inst || bi == .instImplicit
      if bi.isExplicit then go b (acc.push t) inst else go b acc inst
    | rest, acc, inst => (acc, rest, inst)
  go ty #[] false

def externRows (env : Environment) (n : Name) (ty : Expr) : Array ExternRow :=
  match getExternAttrData? env n with
  | none => #[]
  | some data =>
    let (params, res, inst) := explicitTelescope ty
    let mk (backend kind : String) (sym : Option String) : ExternRow :=
      ⟨n.toString, backend, kind, sym, params.size,
       params.map exprSxTop, exprSxTop res, inst⟩
    data.entries.toArray.map fun e =>
      match e with
      | .standard b fn => mk b.toString "standard" (some fn)
      | .inline b pat => mk b.toString "inline" (some pat)
      | .adhoc b => mk b.toString "adhoc" none
      | .opaque => mk "all" "opaque" none

-- Assembly + main ---------------------------------------------------------------

structure CmdFacts where
  names : Array Name
  decls : Array Name
  startLine : Nat
  endLine : Nat
  isPartial : Bool
  deriving Inhabited

structure FileData where
  rel : String
  content : String
  lines : Array String
  imports : Array String
  cmds : Array CmdFacts
  deriving Inhabited

def modName (s : String) : Name :=
  s.splitOn "." |>.foldl Name.str Name.anonymous

def modOfRel (rel : String) : String :=
  let noExt := match rel.splitOn "." with
    | [] => rel
    | parts => String.intercalate "." parts.dropLast
  noExt.replace "/" "."

def dirOfRel (rel : String) : String :=
  String.intercalate "/" (rel.splitOn "/" |>.dropLast)

def main (args : List String) : IO Unit := do
  let usage := "usage: extract <pkgSrcDir> [--prefix <pfx>] [--local-only] <module>..."
  let (srcDir, rest) ← match args with
    | src :: rest => pure (src, rest)
    | _ => throw (IO.userError usage)
  let mut pfx := ""
  let mut localOnly := false
  let mut targetLibs : Array String := #[]
  let mut mods : List String := []
  let mut rest := rest
  while !rest.isEmpty do
    match rest with
    | "--prefix" :: p :: tl => pfx := p; rest := tl
    | "--local-only" :: tl => localOnly := true; rest := tl
    | "--target-lib" :: d :: tl =>
      let dd := if d.endsWith "/" then (d.take (d.length - 1)).toString else d
      targetLibs := targetLibs.push dd; rest := tl
    | m :: tl =>
      if m.startsWith "--" then throw (IO.userError s!"unknown flag {m}\n{usage}")
      else mods := mods ++ [m]; rest := tl
    | [] => break
  if mods.isEmpty then throw (IO.userError usage)
  initSearchPath (← findSysroot)
  let imports := mods.toArray.map fun m => ({ module := modName m } : Import)
  let env ← importModules imports Options.empty 0
  -- target modules: header modules whose olean resolves under a --target-lib dir
  let mut targetMods : Std.HashSet Name := {}
  unless targetLibs.isEmpty do
    for mod in env.header.moduleNames do
      try
        let olean ← findOLean mod
        let s := olean.toString
        if targetLibs.any fun lib => s.startsWith (lib ++ "/") then
          targetMods := targetMods.insert mod
      catch _ => pure ()
  let mut skippedImport := 0
  let mut keptNoModule := 0
  let srcDirPath : System.FilePath := srcDir
  let fps ← try leanFiles srcDirPath
    catch _ => throw (IO.userError s!"cannot walk source dir {srcDir}")
  let base0 := srcDirPath.toString
  let base := if base0.endsWith "/" then (base0.take (base0.length - 1)).toString else base0
  let mut files : Array FileData := #[]
  for fp in fps do
    let content ← IO.FS.readFile fp
    let rel := ((fp.toString.drop (base.length + 1)).toString.replace "\\" "/")
    let imports := (content.splitOn "\n").toArray.filterMap fun line =>
      if line.startsWith "import " then
        ((line.drop "import ".length).toString.splitOn " " |>.head?)
      else none
    let fmap := FileMap.ofString content
    let mut cmds := #[]
    -- scope stack: namespaces contribute qualification, sections only nest
    -- (an `end` closes either; files that build are balanced)
    let mut scopes : Array (Array String) := #[]
    for cmd in parseFile env content rel do
      -- span from the declaration keyword (doc comments and attributes
      -- excluded); fall back to the command start without one
      let startStx := match firstDeclKeyword cmd with
        | some kw =>
          match kw.getPos? with
          | some p => some (fmap.toPosition p).line
          | none => none
        | none => none
      let ats := atomsOf cmd
      if ats.size > 0 && ats[0]! == "namespace" then
        for idn in identsOf cmd do
          for part in idn.toString.splitOn "." do
            scopes := scopes.push #[part]
      else if ats.size > 0 && ats[0]! == "section" then
        scopes := scopes.push #[]
      else if ats.size > 0 && ats[0]! == "mutual" then
        scopes := scopes.push #[] -- mutual blocks end with `end` but qualify nothing
      else if ats.size > 0 && ats[0]! == "end" then
        -- pop one scope per dotted name part (`end System.FilePath`
        -- closes two; a bare `end` closes one)
        let parts := (identsOf cmd).foldl
          (fun acc idn => acc ++ idn.toString.splitOn ".") ([] : List String)
        for _ in [:max 1 parts.length] do
          if !scopes.isEmpty then scopes := scopes.pop
      -- declared names, qualified (explicit `_root_` escapes the stack)
      let mut decls := #[]
      for d in declNamesOf cmd do
        let s := d.toString
        let s := if s.startsWith "_root_." then (s.drop 7).toString else s
        let qual := (scopes.toList.flatMap (·.toList)) ++ [s]
        decls := decls.push (modName (String.intercalate "." qual))
      match cmd.getPos?, cmd.getTailPos? with
      | some p, some q =>
        let kwLine := startStx.getD (fmap.toPosition p).line
        cmds := cmds.push
          { names := identsOf cmd, decls, isPartial := hasAtom cmd "partial"
            startLine := kwLine
            endLine := (fmap.toPosition q).line : CmdFacts }
      | _, _ => pure ()
    files := files.push
      { rel, content, lines := (content.splitOn "\n").toArray
        imports := imports.qsort (· < ·), cmds }
  files := files.qsort (fun a b => a.rel < b.rel)
  IO.eprintln s!"[extract] files: {files.size}"
  -- project declarations
  let mut recs : Array DeclRec := #[]
  let mut envTotal := 0
  let mut skippedPrivate := 0
  let mut skippedKind := 0
  for (_, cinfo) in env.constants.toList do
    envTotal := envTotal + 1
    if !underPrefix pfx cinfo.name then continue
    if isPrivateConst cinfo.name then
      skippedPrivate := skippedPrivate + 1
      continue
    unless targetLibs.isEmpty do
      match env.getModuleIdxFor? cinfo.name with
      | none =>
        keptNoModule := keptNoModule + 1
      | some midx =>
        match env.header.moduleNames[midx.toNat]? with
        | some mn =>
          if !targetMods.contains mn then
            skippedImport := skippedImport + 1
            continue
        | none =>
          keptNoModule := keptNoModule + 1
    match mkDeclRec cinfo with
    | none => skippedKind := skippedKind + 1
    | some r => recs := recs.push r
  recs := recs.qsort (fun a b => a.name.toString < b.name.toString)
  IO.eprintln s!"[extract] recs: {recs.size} (env: {envTotal})"
  -- positions, two tiers. Primary: declared (namespace-qualified) names,
  -- exact: full names are unique in the environment, so this cannot
  -- misattribute. Fallback: any ident, gated by the parent rule (the
  -- parent must be a namespace or declared in the same command), so
  -- use-sites position projections but never generated constants.
  let mut declIdx : Std.HashMap String DeclPos := {}
  let mut identIdx : Std.HashMap String (Array (DeclPos × Array Name)) := {}
  for f in files do
    for c in f.cmds do
      let pos : DeclPos := ⟨f.rel, c.startLine, c.endLine⟩
      for d in c.decls do
        let k := d.toString
        if !(declIdx.contains k) then
          declIdx := declIdx.insert k pos
      for idn in c.names do
        let k := idn.toString
        identIdx := identIdx.insert k (((identIdx.get? k).getD #[]).push (pos, c.decls))
  let mut posH : Std.HashMap Name DeclPos := {}
  let mut unmatched := 0
  for r in recs do
    let full := r.name.toString
    match declIdx.get? full with
    | some p => posH := posH.insert r.name p
    | none =>
      let parts := full.splitOn "."
      let parentStr := String.intercalate "." parts.dropLast
      let parentIsConst := parentStr != "" && env.contains (modName parentStr)
      let mut found : Option DeclPos := none
      -- longest spelling first (most specific), then source order
      for i in [:parts.length] do
        if found.isSome then break
        let sp := String.intercalate "." (parts.drop i)
        for (p, decls) in (identIdx.get? sp).getD #[] do
          if found.isSome then break
          if !parentIsConst then
            found := some p
          else
            for d in decls do
              if parentStr == d.toString || parentStr.endsWith ("." ++ d.toString) then
                found := some p
                break
      match found with
      | some p => posH := posH.insert r.name p
      | none => unmatched := unmatched + 1
  -- constructors take their inductive's span (they declare no source ident)
  for r in recs do
    if r.kind == "constructor" && !(posH.contains r.name) then
      match env.find? r.name with
      | some (.ctorInfo v) =>
        match posH.get? v.induct with
        | some p => posH := posH.insert r.name p
        | none => pure ()
      | _ => pure ()
  unmatched := (recs.filter fun r => !(posH.contains r.name)).size
  -- --local-only: drop declarations with no position in the walked sources
  -- (dependency and generated code); the package keeps its positioned rows
  if localOnly then
    recs := recs.filter fun r => posH.contains r.name
  let names := recs.map (·.name)
  let nameSet : Std.HashSet Name := names.foldl (·.insert ·) {}
  let isProj (n : Name) : Bool := nameSet.contains n
  let findPos (n : Name) : Option DeclPos := posH.get? n
  let fileLines (rel : String) : Array String :=
    (files.find? (fun f => f.rel == rel)).map (·.lines) |>.getD #[]
  let digestOf (rel : String) (s e : Nat) : String :=
    let ls := fileLines rel
    if ls.isEmpty || s < 1 then ""
    else
      let span := (List.range' s (e - s + 1)).toArray.filterMap (ls[· - 1]?)
      toString (hash (String.intercalate "\n" span.toList))
  -- call edges (project-only) + trust fixpoints
  let edges := recs.map fun r => (r.name, r.refs.filter isProj)
  let sorryDirect := recs.filterMap fun r =>
    if r.refs.any (fun n => n.toString.endsWith "sorryAx") then some r.name
    else none
  let sorryTrans := closeSeeds edges sorryDirect
  let mut directMap : Std.HashMap Name (Array Name) := {}
  for r in recs do
    directMap := directMap.insert r.name (r.refs.filter fun n =>
      match env.find? n with
      | some (.axiomInfo _) => true
      | _ => false)
  let (axiomUsers, axCapped) := transAxioms edges fun n =>
    (directMap.get? n).getD #[]
  IO.eprintln "[extract] trust done"
  -- function + class rows
  let mut fnRows : Array String := #[]
  let mut classRows : Array String := #[]
  let mut startRows : Array String := #[]
  let mut joinRows : Array String := #[]
  let mut skippedHits := 0
  let mut emptyTasks := 0
  let mut externalRefs := 0
  for r in recs do
    externalRefs := externalRefs + (r.refs.filter (!isProj ·)).size
    let q := r.name.toString
    let (file, start, fin) := match findPos r.name with
      | some p => (p.file, p.startLine, p.endLine)
      | none => ("", 0, 0)
    let mod := if file == "" then "" else modOfRel file
    let digest := if file == "" then "" else digestOf file start fin
    if r.kind == "inductive" then
      let isStruct := isStructure env r.name
      let fields := if isStruct then getStructureFields env r.name else #[]
      -- a structure field's type is its projection's result type
      let frows := (fields.toList.map fun f =>
        let pty := match env.find? (Name.str r.name f.toString) with
          | some pinfo =>
            let (_, res, _) := explicitTelescope pinfo.type
            exprSxTop res
          | none => ""
        jobj [("name", jstr f.toString), ("type", jstr pty),
              ("type_args", jarr []), ("final", jbool false),
              ("volatile", jbool false), ("line", toString start),
              ("static", jbool false), ("init", jstr ""), ("assigned", jbool false)])
      -- constructor argument types (all explicit binders; params included:
      -- harmless for parent-link detection, which only asks whether an
      -- argument mentions the inductive itself)
      let ctors := match env.find? r.name with
        | some (.inductInfo v) => v.ctors.toArray
        | _ => #[]
      let crows := (ctors.toList.map fun cn =>
        let args := match (env.find? cn).map (·.type) with
          | some ty =>
            let (ps, _, _) := explicitTelescope ty
            ps.toList.map exprSxTop
          | none => []
        jobj [("name", jstr cn.toString),
              ("args", jarr (args.map jstr))])
      classRows := classRows.push (jobj
        [("name", jstr q), ("file", jstr file), ("module", jstr mod),
         ("kind", jstr (if isStruct then "struct" else "inductive")),
         ("start", toString start), ("end", toString fin),
         ("public", jbool true), ("abstract", jbool false),
         ("bases", jarr []), ("lib_ancestors", jarr []),
         ("digest", jstr digest), ("fields", jarr frows),
         ("ctors", jarr crows)])
      continue
    let cinfo := (env.find? r.name).get!
    let fkind := match r.kind with
      | "axiom" => "axiom" | "constructor" => "constructor"
      | "theorem" => "theorem" | _ => "method"
    let pub := fkind != "axiom" && fkind != "constructor"
    let calls := ((r.refs.filter isProj).toList.map fun t =>
      jobj [("status", jstr "proj"), ("targets", jarr [jstr t.toString]),
            ("held", jarr []), ("line", toString start), ("text", jstr t.toString)])
    let mut accs : Array String := #[]
    if let some v := cinfo.value? (allowOpaque := true) then
      for h in findApps v do
        let rw := if hasSuffix h.op refReadSuffixes then some "read"
          else if hasSuffix h.op refWriteSuffixes then some "write" else none
        if let some rw := rw then
          match env.find? h.op with
          | none => skippedHits := skippedHits + 1
          | some oci =>
            let i := firstExplicitIdx oci.type
            match h.args[i]? with
            | none => skippedHits := skippedHits + 1
            | some refArg =>
              let refSx := exprSx refArg h.ctx
              let row := jobj
                [("state", jstr refSx), ("rw", jstr rw),
                 ("line", toString start), ("via", jstr "attribute"),
                 ("held", jarr []), ("construction", jbool false),
                 ("sync", jbool false), ("volatile", jbool false),
                 ("final", jbool false), ("static", jbool false),
                 ("recv", jstr "?"), ("value", jstr "?"),
                 ("op", jstr h.op.toString)]
              if !accs.contains row then accs := accs.push row
        else if hasSuffix h.op taskSuffixes then
          match env.find? h.op with
          | none => skippedHits := skippedHits + 1
          | some oci =>
            let i := firstExplicitIdx oci.type
            match h.args[i]? with
            | none => skippedHits := skippedHits + 1
            | some act =>
              let tgts := dedupNames ((collectConsts act).filter isProj)
              if tgts.isEmpty then
                emptyTasks := emptyTasks + 1
              else
                let row := jobj
                  [("kind", jstr "thread"),
                   ("targets", jarr (tgts.toList.map (jstr ·.toString))),
                   ("function", jstr q), ("file", jstr file),
                   ("line", toString start), ("text", jstr h.op.toString),
                   ("api", jstr "task"), ("workers", "null"), ("executor", jstr "")]
                if !startRows.contains row then startRows := startRows.push row
        else if isJoinOp h.op then
          match env.find? h.op with
          | none => skippedHits := skippedHits + 1
          | some oci =>
            let i := firstExplicitIdx oci.type
            match h.args[i]? with
            | none => skippedHits := skippedHits + 1
            | some taskArg =>
              -- the waited task's spelling (a bound task reads `VAR(t)`;
              -- spawn↔join pairing is future work, the spelling is the key)
              let row := jobj
                [("function", jstr q), ("file", jstr file),
                 ("line", toString start), ("text", jstr h.op.toString),
                 ("value", jstr (exprSx taskArg h.ctx))]
              if !joinRows.contains row then joinRows := joinRows.push row
    fnRows := fnRows.push (jobj
      [("q", jstr q), ("class", jstr ""), ("file", jstr file),
       ("module", jstr mod), ("kind", jstr fkind),
       ("start", toString start), ("end", toString fin),
       ("public", jbool pub), ("static", jbool false),
       ("synchronized", jbool false), ("safety", jstr r.safety),
       ("digest", jstr digest),
       ("calls", jarr calls), ("accesses", jarr accs.toList),
       ("acquires", jarr []),
       ("refs", jarr (r.refs.toList.map (jstr ·.toString))),
       ("type", jstr r.typeSx)])
  -- trust section: native_decide is a line-based word scan (isolated
  -- parsing sees builtins only, so tactic tokens in error regions vanish
  -- from the syntax tree; see the header note). Comments are stripped
  -- (nested block comments, `--` to end of line); string contents are not.
  let stripLine : String → Nat → String × Nat
    | line, depth =>
      let rec go : List Char → Nat → List Char → String × Nat
        | [], d, acc => (String.ofList acc.reverse, d)
        | '/' :: '-' :: rest, d, acc => go rest (d + 1) acc
        | '-' :: '/' :: rest, d, acc => go rest (d - 1) acc
        | '-' :: '-' :: _, 0, acc => (String.ofList acc.reverse, 0)
        | c :: rest, 0, acc => go rest 0 (c :: acc)
        | _ :: rest, d, acc => go rest d acc
      go line.toList depth []
  let mut nativeRows : Array String := #[]
  let mut nativeLines : Array (String × Array Nat) := #[]
  for f in files do
    let mut flines : Array Nat := #[]
    let mut depth := 0
    for i in [:f.lines.size] do
      let (code, depth') := stripLine (f.lines[i]!) depth
      depth := depth'
      let words := (code.split
        (fun c => !c.isAlphanum && c != '_')).toList.map (·.toString)
      if words.contains "native_decide" then
        let ln := i + 1
        flines := flines.push ln
        for r in recs do
          match findPos r.name with
          | some p =>
            if p.file == f.rel && p.startLine <= ln && ln <= p.endLine then
              nativeRows := nativeRows.push (jobj
                [("decl", jstr r.name.toString), ("file", jstr f.rel),
                 ("line", toString ln)])
          | none => pure ()
    if !flines.isEmpty then nativeLines := nativeLines.push (f.rel, flines)
  let mut extRows : Array String := #[]
  for r in recs do
    let ty := (env.find? r.name).map (·.type) |>.getD (.sort .zero)
    for e in externRows env r.name ty do
      extRows := extRows.push (jobj
        [("decl", jstr e.decl), ("backend", jstr e.backend),
         ("kind", jstr e.kind),
         ("sym", match e.sym with | some s => jstr s | none => "null"),
         ("lean_arity", toString e.arity),
         ("lean_params", jarr (e.params.toList.map jstr)),
         ("lean_result", jstr e.result),
         ("has_instances", jbool e.hasInstances)])
  let simpArr (xs : Array Name) : Array String := xs.map (jstr ·.toString)
  -- `partial` is syntactic: well-founded definitions elaborate to the same
  -- safe-wrapper-plus-`._unsafe_rec` shape as user `partial def`s (the
  -- environment cannot tell them apart), so a declaration is partial iff
  -- its command carries the `partial` atom. A mutual block shares one
  -- command: mixed partial/safe mutuals over-approximate (rare; documented).
  let mut partialCmds : Std.HashSet (String × Nat) := {}
  for f in files do
    for c in f.cmds do
      if c.isPartial then partialCmds := partialCmds.insert (f.rel, c.startLine)
  let partialNames := (recs.filter fun r =>
    match findPos r.name with
    | some p => partialCmds.contains (p.file, p.startLine)
    | none => false).map (·.name)
  let axRows := axiomUsers.map fun (d, us) =>
    jobj [("decl", jstr d.toString), ("axioms", jarr ((simpArr us).toList))]
  let unsafeRows := simpArr ((recs.filter (·.safety == "unsafe")).map (·.name))
  let fileRows := files.toList.map fun f =>
    jobj [("path", jstr f.rel), ("package", jstr (dirOfRel f.rel)),
          ("error", "null")]
  let importsObj := jobj (files.toList.map fun f =>
    (f.rel, jarr (f.imports.toList.map jstr)))
  let stats := jobj
    [("env_total", toString envTotal), ("emitted", toString recs.size),
     ("skipped_private", toString skippedPrivate),
     ("skipped_kind", toString skippedKind),
     ("unmatched_pos", toString unmatched),
     ("skipped_hits", toString skippedHits),
     ("empty_tasks", toString emptyTasks),
     ("external_refs", toString externalRefs),
     ("axiom_capped", jbool axCapped),
     ("dropped_nonlocal", toString (if localOnly then unmatched else 0)),
     ("skipped_import", toString skippedImport),
     ("kept_no_module", toString keptNoModule)]
  let limits := jarr (List.map jstr
    ["v0: call/access/start rows are declaration-granular (elaborated terms carry no spans)",
     "v0: ref identity is the s-expression of the ref argument (spelling, not aliasing)",
     "v0: private declarations, recursors and quotients are skipped and counted",
     "v0: native_decide is a line-based word scan (isolated parsing sees builtins only)",
     "v0: proof-term edges are included (runtime erasure is not modeled)",
     "v0: join rows are unpaired (no happens-before edges); structure bases are empty",
     "v0: field types are populated for structures (s-expressions); inductives other than structures are not"])
  -- per-source content hashes (option D step 2): exactly Lean's `ByteArray` hash of the
  -- bytes read, which `index.lean_hash.source_hash_int` recomputes. Ingestion refuses an
  -- export whose hashes disagree with the tree, so a stale export can never be read as fresh.
  let srcHashes := files.toList.map fun f =>
    (f.rel, jstr (hex16 (hash f.content.toUTF8)))
  IO.eprintln "[extract] emitting"
  let out ← IO.getStdout
  out.putStr "{\"dxfacts_raw\":1,\"language\":"
  out.putStr (jstr "lean")
  out.putStr ",\"provenance\":{\"reader\":\"lean-extract\"}"
  out.putStr ",\"files\":"
  out.putStr (jarr fileRows)
  out.putStr ",\"source_hashes\":"
  out.putStr (jobj srcHashes)

  out.putStr ",\"classes\":"
  writeArr out classRows
  out.putStr ",\"functions\":"
  writeArr out fnRows
  out.putStr ",\"starts\":"
  writeArr out startRows
  out.putStr ",\"task_joins\":"
  writeArr out joinRows
  out.putStr ",\"imports\":"
  out.putStr importsObj
  out.putStr ",\"lean_trust\":{\"sorry_direct\":"
  writeArr out (simpArr sorryDirect)
  out.putStr ",\"sorry_trans\":"
  writeArr out (simpArr sorryTrans)
  out.putStr ",\"axioms\":"
  writeArr out axRows
  out.putStr ",\"unsafe\":"
  writeArr out unsafeRows
  out.putStr ",\"partial\":"
  writeArr out (simpArr partialNames)
  out.putStr ",\"native_decide\":"
  writeArr out nativeRows
  out.putStr ",\"native_lines\":"
  out.putStr (jobj (nativeLines.toList.map fun (f, ls) =>
    (f, jarr (ls.toList.map toString))))
  out.putStr ",\"extern\":"
  writeArr out extRows
  out.putStr "},\"stats\":"
  out.putStr stats
  out.putStr ",\"limits\":"
  out.putStr limits
  out.putStr "}\n"
