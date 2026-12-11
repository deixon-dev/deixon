package main

import (
	"fmt"
	"go/ast"
	"go/types"
	"regexp"
	"sort"
	"strings"

	"golang.org/x/tools/go/packages"
)

// Doc-comment concurrency contracts: narrow, fixture-pinned
// phrases. Exclusive wins over safe (it contains "thread-safe" as a
// substring); both are case-insensitive.
var exclusiveContractRe = regexp.MustCompile(`(?i)must not be (used|copied|called) concurrently|must not be copied after first use|not safe for concurrent use|not thread-safe|single-threaded`)
var safeContractRe = regexp.MustCompile(`(?i)safe for concurrent use|thread-safe`)

// contractsForDoc records the doc comment's concurrency contract, if any,
// against the declared type or func. A grouped GenDecl's shared doc is
// skipped (it documents no single spec; documented limitation).
func (w *walker) contractsForDoc(rel, target, on string, doc *ast.CommentGroup) {
	if doc == nil {
		return
	}
	text := doc.Text()
	kind, phrase := "", ""
	if m := exclusiveContractRe.FindString(text); m != "" {
		kind, phrase = "exclusive-use", m
	} else if m := safeContractRe.FindString(text); m != "" {
		kind, phrase = "concurrent-safe", m
	} else {
		return
	}
	w.m.contracts = append(w.m.contracts, map[string]any{
		"target": target, "on": on, "kind": kind, "phrase": phrase,
		"file": rel, "line": w.line(doc),
	})
}

// walker emits one loaded package's files into the model.
type walker struct {
	m        *model
	p        *packages.Package
	info     *types.Info
	pkgdirs  map[*types.Package]string // package -> root-relative dir
	pkgpaths map[string]string         // import path -> dir (cross-universe)
	deferred int                       // >0 while walking a defer's call: its channel ops run at return
}

func newWalker(m *model, p *packages.Package, pkgdirs map[*types.Package]string,
	pkgpaths map[string]string) *walker {
	return &walker{m: m, p: p, pkgdirs: pkgdirs, pkgpaths: pkgpaths}
}

// dirOfPkg resolves a types.Package to its root-relative dir: the pointer
// when this universe loaded it (exact for single-module and ad-hoc
// "command-line-arguments" loads), else the import-path index (each
// module loads in its own type universe, so a cross-module reference
// misses the pointer map). Ad-hoc packages stay pointer-only: they all
// share one import path.
func (w *walker) dirOfPkg(tp *types.Package) (string, bool) {
	if tp == nil {
		return "", false
	}
	if d, ok := w.pkgdirs[tp]; ok {
		return d, true
	}
	if p := tp.Path(); p != "" && p != "command-line-arguments" {
		if d, ok := w.pkgpaths[p]; ok {
			return d, true
		}
	}
	return "", false
}

// dirFor resolves a types.Package to its root-relative dir, "" when it is
// none of ours.
func (w *walker) dirFor(tp *types.Package) string {
	d, _ := w.dirOfPkg(tp)
	return d
}

func (w *walker) file(f *ast.File, rel string) {
	if w.p.TypesInfo == nil {
		return
	}
	w.info = w.p.TypesInfo
	dir := dirOf(rel)
	w.imports(f, rel)
	prefix := qual(dir)
	dot := prefix
	if dot != "" {
		dot += "."
	}
	// pass 1: structs
	for _, d := range f.Decls {
		gd, ok := d.(*ast.GenDecl)
		if !ok {
			continue
		}
		for _, s := range gd.Specs {
			ts, ok := s.(*ast.TypeSpec)
			if !ok || ts.Assign.IsValid() {
				continue // skip aliases
			}
			st, ok := ts.Type.(*ast.StructType)
			if !ok {
				continue
			}
			w.struct_(rel, dir, dot+ts.Name.Name, ts, st)
		}
	}
	// pass 2: funcs and methods
	for _, d := range f.Decls {
		fd, ok := d.(*ast.FuncDecl)
		if !ok || fd.Body == nil {
			continue
		}
		recv := ""
		if fd.Recv != nil && len(fd.Recv.List) > 0 {
			recv = recvName(fd.Recv.List[0].Type)
		}
		q := dot + fd.Name.Name
		cls := ""
		if recv != "" {
			cls = dot + recv
			q = cls + "." + fd.Name.Name
		}
		w.func_(rel, dir, q, cls, fd, fd.Body, nil)
	}
	// pass 3: doc-comment contracts on types and funcs
	for _, d := range f.Decls {
		gd, ok := d.(*ast.GenDecl)
		if ok {
			for _, s := range gd.Specs {
				ts, ok := s.(*ast.TypeSpec)
				if !ok {
					continue
				}
				doc := ts.Doc
				if doc == nil && len(gd.Specs) == 1 {
					doc = gd.Doc // ungrouped: the comment documents the one spec
				}
				if doc == nil {
					continue
				}
				w.contractsForDoc(rel, dot+ts.Name.Name, "type", doc)
			}
			continue
		}
		fd, ok := d.(*ast.FuncDecl)
		if !ok || fd.Body == nil {
			continue
		}
		recv := ""
		if fd.Recv != nil && len(fd.Recv.List) > 0 {
			recv = recvName(fd.Recv.List[0].Type)
		}
		q := dot + fd.Name.Name
		if recv != "" {
			q = dot + recv + "." + fd.Name.Name
		}
		w.contractsForDoc(rel, q, "func", fd.Doc)
	}
}

// globals emits one row per package-level variable of a project package:
// the declaration @code resolves for Go package state.
// Names use varQ, the exact key accesses use, so resolution aligns by
// construction. Skips blank and excluded-file vars (project filtering
// is the walk loop's, as for funcs and structs).
func (w *walker) globals(p *packages.Package) {
	if p.Types == nil {
		return
	}
	scope := p.Types.Scope()
	if scope == nil {
		return
	}
	for _, name := range scope.Names() {
		if name == "_" {
			continue
		}
		v, ok := scope.Lookup(name).(*types.Var)
		if !ok {
			continue
		}
		pos := p.Fset.Position(v.Pos())
		if !pos.IsValid() {
			continue
		}
		rel := slashRel(w.m.root, pos.Filename)
		if rel == "" || excludedDirOf(rel) || strings.HasSuffix(rel, "_test.go") {
			continue
		}
		w.m.vars = append(w.m.vars, map[string]any{
			"name": w.varQ(v), "package": dirOf(rel), "file": rel,
			"line": pos.Line, "type": types.TypeString(v.Type(), nil),
			"public": ast.IsExported(v.Name()),
		})
	}
}

func (w *walker) imports(f *ast.File, rel string) {
	out := []string{}
	for _, s := range f.Imports {
		path := strings.Trim(s.Path.Value, `"`)
		out = append(out, path)
	}
	sort.Strings(out)
	w.m.imports[rel] = out
}

func recvName(e ast.Expr) string {
	switch t := e.(type) {
	case *ast.StarExpr:
		return recvName(t.X)
	case *ast.IndexExpr:
		return recvName(t.X)
	case *ast.IndexListExpr:
		return recvName(t.X)
	case *ast.Ident:
		return t.Name
	case *ast.SelectorExpr:
		return t.Sel.Name
	}
	return ""
}

func (w *walker) line(n ast.Node) int {
	return w.p.Fset.Position(n.Pos()).Line
}

func (w *walker) endLine(n ast.Node) int {
	return w.p.Fset.Position(n.End()).Line
}

func (w *walker) struct_(rel, dir, name string, ts *ast.TypeSpec, st *ast.StructType) {
	var fields []map[string]any
	if fields == nil {
		fields = []map[string]any{}
	}
	for _, f := range st.Fields.List {
		typ := render(f.Type)
		if len(f.Names) == 0 {
			// embedded: the type expression is the name
			fields = append(fields, w.field(rel, typ, typ, f))
			continue
		}
		for _, n := range f.Names {
			fields = append(fields, w.field(rel, n.Name, typ, f))
		}
	}
	pos, end := w.line(ts), w.endLine(ts)
	if ts.Doc != nil {
		pos = w.line(ts.Doc)
	}
	w.m.classes = append(w.m.classes, map[string]any{
		"name": name, "file": rel, "module": dir, "kind": "struct",
		"start": pos, "end": end, "public": ast.IsExported(shortName(name)),
		"abstract": false, "bases": []string{}, "lib_ancestors": []string{},
		"digest": w.m.digest(rel, pos, end), "fields": fields,
	})
}

func (w *walker) field(rel, name, typ string, f *ast.Field) map[string]any {
	return map[string]any{
		"name": name, "type": typ, "type_args": []string{},
		"final": false, "volatile": false, "line": w.line(f),
		"static": false, "init": "", "assigned": false,
	}
}

func shortName(q string) string {
	if i := strings.LastIndex(q, "."); i >= 0 {
		return q[i+1:]
	}
	return q
}

// fnctx is one function under emission: its rows plus the lock spans and
// parameter layout its body walk needs.
type fnctx struct {
	q       string
	cls     string
	rel     string
	dir     string
	rows    map[string]any
	spans   []span
	params  map[string]int // name -> arg index (receiver excluded)
	recv    string         // receiver variable name, "" for funcs
	recvQ   string         // receiver struct q, "" for funcs
	recvVar *types.Var     // the receiver variable itself (nil for funcs; its identity)
	base    []string       // enclosing held locks (func literals)
	start   int            // first line (locals test)
	end     int
}

type span struct {
	lock       string
	start, end int
}

func (w *walker) func_(rel, dir, q, cls string, fd *ast.FuncDecl, body *ast.BlockStmt, base []string) {
	f := map[string]any{
		"q": q, "class": cls, "file": rel, "module": dir, "kind": "method",
		"start": w.line(fd), "end": w.endLine(fd),
		"public": w.isEntry(fd),
		"static": false, "synchronized": false,
		"returns_new": false, "returns_self": false, "returns_new_classes": []string{},
		"abstract": false, "publishes_self": false, "anon_type": "",
		"digest":   w.m.digest(rel, w.line(fd), w.endLine(fd)),
		"calls":    []map[string]any{},
		"accesses": []map[string]any{},
		"acquires": []map[string]any{},
		"throws":   []string{}, "throw_lines": []int{}, "tries": []int{},
	}
	c := &fnctx{q: q, cls: cls, rel: rel, dir: dir, rows: f, base: base,
		params: map[string]int{}, start: w.line(fd), end: w.endLine(fd)}
	if fd.Recv != nil && len(fd.Recv.List) > 0 {
		for _, n := range fd.Recv.List[0].Names {
			c.recv = n.Name
			if v, ok := w.info.Defs[n].(*types.Var); ok {
				c.recvVar = v
			}
			break
		}
		c.recvQ = cls
	}
	idx := 0
	names := []string{}
	if fd.Type.Params != nil {
		for _, fl := range fd.Type.Params.List {
			for _, n := range fl.Names {
				c.params[n.Name] = idx
				names = append(names, n.Name)
				idx++
			}
			if len(fl.Names) == 0 {
				names = append(names, "")
				idx++
			}
		}
	}
	f["params"] = names
	f["recv"] = c.recv
	c.spans = w.collectLocks(c, body)
	w.stmts(c, body.List)
	for _, s := range c.spans {
		f["acquires"] = append(f["acquires"].([]map[string]any), map[string]any{
			"lock": s.lock, "line": s.start, "end": s.end, "on": "mutex", "type": "mutex",
		})
	}
	w.m.funcs[q] = f
}

// isEntry: exported funcs and methods, plus main and init, which the runtime calls.
func (w *walker) isEntry(fd *ast.FuncDecl) bool {
	n := fd.Name.Name
	return ast.IsExported(n) || (fd.Recv == nil && (n == "main" || n == "init"))
}

// literal emits a func literal under its own q, inheriting the held locks at
// its creation line (lexical, flow-insensitive).
func (w *walker) literal(c *fnctx, lit *ast.FuncLit) string {
	pos := w.p.Fset.Position(lit.Pos())
	q := fmt.Sprintf("%s$func@%d:%d", c.q, pos.Line, pos.Column)
	f := map[string]any{
		"q": q, "class": c.cls, "file": c.rel, "module": c.dir, "kind": "lambda",
		"start": pos.Line, "end": w.endLine(lit),
		"public": false,
		"static": false, "synchronized": false,
		"returns_new": false, "returns_self": false, "returns_new_classes": []string{},
		"abstract": false, "publishes_self": false, "anon_type": "",
		"digest":   w.m.digest(c.rel, pos.Line, w.endLine(lit)),
		"calls":    []map[string]any{},
		"accesses": []map[string]any{},
		"acquires": []map[string]any{},
		"throws":   []string{}, "throw_lines": []int{}, "tries": []int{},
	}
	l := &fnctx{q: q, cls: c.cls, rel: c.rel, dir: c.dir, rows: f, base: c.heldAt(pos.Line),
		params: map[string]int{}, start: pos.Line, end: w.endLine(lit),
		recv: c.recv, recvQ: c.recvQ, recvVar: c.recvVar} // closures share the method's receiver
	idx := 0
	names := []string{}
	if lit.Type.Params != nil {
		for _, fl := range lit.Type.Params.List {
			for _, n := range fl.Names {
				l.params[n.Name] = idx
				names = append(names, n.Name)
				idx++
			}
			if len(fl.Names) == 0 {
				names = append(names, "")
				idx++
			}
		}
	}
	f["params"] = names
	f["recv"] = ""
	l.spans = w.collectLocks(l, lit.Body)
	saved := w.deferred               // the literal's body runs at its own lines when it is called, not at the
	w.deferred = 0                    // deferring site: only the defer's own call is deferred
	w.stmts(l, lit.Body.List)
	w.deferred = saved
	for _, s := range l.spans {
		f["acquires"] = append(f["acquires"].([]map[string]any), map[string]any{
			"lock": s.lock, "line": s.start, "end": s.end, "on": "mutex", "type": "mutex",
		})
	}
	w.m.funcs[q] = f
	return q
}

func (c *fnctx) heldAt(line int) []string {
	out := []string{}
	out = append(out, c.base...)
	for _, s := range c.spans {
		if s.start <= line && line <= s.end {
			out = append(out, s.lock)
		}
	}
	sort.Strings(out)
	return out
}
