package main

import (
	"go/ast"
	"go/token"
	"go/types"
)

// This file walks statements and expressions, emitting calls, accesses,
// starts and channel operations. Reads and writes are threaded explicitly:
// assignment targets walk in write mode, op-assignments and ++/-- in
// read-write mode, everything else in read mode.

type mode int

const (
	mRead mode = iota
	mWrite
	mRW
	mNone // declarations' type expressions: no access
)

func (w *walker) stmts(c *fnctx, list []ast.Stmt) {
	for _, s := range list {
		w.stmt(c, s)
	}
}

func (w *walker) stmt(c *fnctx, s ast.Stmt) {
	switch t := s.(type) {
	case *ast.ExprStmt:
		w.expr(c, t.X, mRead)
	case *ast.AssignStmt:
		m := mWrite
		if t.Tok != token.ASSIGN && t.Tok != token.DEFINE {
			m = mRW
		}
		for _, e := range t.Lhs {
			w.expr(c, e, m)
		}
		for _, e := range t.Rhs {
			w.expr(c, e, mRead)
		}
		w.alloc(c, t.Lhs, t.Rhs, w.line(t))
	case *ast.IncDecStmt:
		w.expr(c, t.X, mRW)
	case *ast.IfStmt:
		if t.Init != nil {
			w.stmt(c, t.Init)
		}
		w.expr(c, t.Cond, mRead)
		w.stmts(c, t.Body.List)
		if t.Else != nil {
			w.stmt(c, t.Else)
		}
	case *ast.ForStmt:
		if t.Init != nil {
			w.stmt(c, t.Init)
		}
		if t.Cond != nil {
			w.expr(c, t.Cond, mRead)
		}
		if t.Post != nil {
			w.stmt(c, t.Post)
		}
		w.stmts(c, t.Body.List)
	case *ast.RangeStmt:
		w.expr(c, t.X, mRead)
		if tv, ok := w.info.Types[unparen(t.X)]; ok {
			if _, ok := tv.Type.(*types.Chan); ok {
				w.chanop(c, "recv", t.X, w.line(t))
			}
		}
		if t.Key != nil {
			w.expr(c, t.Key, mWrite)
		}
		if t.Value != nil {
			w.expr(c, t.Value, mWrite)
		}
		w.stmts(c, t.Body.List)
	case *ast.GoStmt:
		w.go_(c, t)
	case *ast.DeferStmt:
		// the call runs at the function's return, not here: its channel ops are marked so, and a
		// deferred close is never a close before a send written in the body
		w.deferred++
		w.call(c, t.Call, w.line(t))
		w.deferred--
	case *ast.ReturnStmt:
		for _, e := range t.Results {
			w.expr(c, e, mRead)
		}
	case *ast.SendStmt:
		w.expr(c, t.Chan, mRead)
		w.expr(c, t.Value, mRead)
		w.chanop(c, "send", t.Chan, w.line(t))
	case *ast.SelectStmt:
		defarm := false
		for _, s := range t.Body.List {
			cc, ok := s.(*ast.CommClause)
			if !ok {
				continue
			}
			if cc.Comm == nil {
				defarm = true
			}
			w.comm(c, cc)
		}
		w.selectGuards(c, t)
		// the select itself, for blocking_at (a default arm never blocks)
		w.m.chanops = append(w.m.chanops, map[string]any{
			"function": c.q, "line": w.line(t), "kind": "select", "value": "?",
			"default": defarm,
		})
	case *ast.SwitchStmt:
		if t.Init != nil {
			w.stmt(c, t.Init)
		}
		if t.Tag != nil {
			w.expr(c, t.Tag, mRead)
		}
		w.stmt(c, t.Body)
	case *ast.TypeSwitchStmt:
		if t.Init != nil {
			w.stmt(c, t.Init)
		}
		w.stmt(c, t.Body)
	case *ast.BlockStmt:
		w.stmts(c, t.List)
	case *ast.CaseClause:
		for _, e := range t.List {
			w.expr(c, e, mRead)
		}
		w.stmts(c, t.Body)
	case *ast.DeclStmt:
		w.decl(c, t.Decl)
	case *ast.LabeledStmt:
		w.stmt(c, t.Stmt)
	case *ast.BranchStmt, *ast.EmptyStmt:
		// nothing to read
	}
}

func (w *walker) comm(c *fnctx, cc *ast.CommClause) {
	if cc.Comm == nil {
		w.stmts(c, cc.Body) // default arms walk too (calls/accesses/chanops were dropped)
		return
	}
	switch t := cc.Comm.(type) {
	case *ast.SendStmt:
		w.expr(c, t.Chan, mRead)
		w.expr(c, t.Value, mRead)
		w.chanop(c, "send", t.Chan, w.line(t))
	case *ast.ExprStmt:
		w.expr(c, t.X, mRead) // a receive records its chanop in expr (no second row here)
	case *ast.AssignStmt:
		for _, e := range t.Rhs {
			w.expr(c, e, mRead)
		}
		for _, e := range t.Lhs {
			w.expr(c, e, mWrite)
		}
	}
	w.stmts(c, cc.Body)
}

func (w *walker) decl(c *fnctx, d ast.Decl) {
	gd, ok := d.(*ast.GenDecl)
	if !ok {
		return
	}
	for _, s := range gd.Specs {
		vs, ok := s.(*ast.ValueSpec)
		if !ok {
			continue
		}
		for _, v := range vs.Values {
			w.expr(c, v, mRead)
		}
		for _, n := range vs.Names {
			if obj, ok := w.info.Defs[n]; ok {
				if v, ok := obj.(*types.Var); ok && v.Pkg() != nil && w.isProject(v.Pkg()) &&
					v.Parent() == v.Pkg().Scope() {
					w.access(c, w.varQ(v), "write", w.line(n), "attribute", true, "?")
				}
			}
			// var ch chan T: a channel alloc site for the probe
			if vs.Type != nil {
				if _, ok := unparen(vs.Type).(*ast.ChanType); ok {
					w.m.allocs = append(w.m.allocs, map[string]any{
						"function": c.q, "line": w.line(n), "name": n.Name, "kind": "var",
					})
				}
			}
		}
		var lhs []ast.Expr
		for _, n := range vs.Names {
			lhs = append(lhs, n)
		}
		w.alloc(c, lhs, vs.Values, w.line(s))
	}
}

// alloc records `x = make(chan ...)` sites for the alias probe.
func (w *walker) alloc(c *fnctx, lhs, rhs []ast.Expr, line int) {
	for _, e := range rhs {
		call, ok := unparen(e).(*ast.CallExpr)
		if !ok || !isBuiltin(call, "make") || len(call.Args) == 0 {
			continue
		}
		if _, ok := unparen(call.Args[0]).(*ast.ChanType); !ok {
			continue
		}
		name := "?"
		for _, l := range lhs {
			if id, ok := unparen(l).(*ast.Ident); ok {
				name = id.Name
				break
			}
		}
		w.m.allocs = append(w.m.allocs, map[string]any{
			"function": c.q, "line": line, "name": name, "kind": "make",
		})
	}
}

func (w *walker) expr(c *fnctx, e ast.Expr, m mode) {
	switch t := unparen(e).(type) {
	case *ast.Ident:
		w.ident(c, t, m)
	case *ast.SelectorExpr:
		w.selector(c, t, m)
	case *ast.IndexExpr:
		w.expr(c, t.X, mRead)
		w.expr(c, t.Index, mRead)
		if st, ok := w.sharedBase(c, t.X, render(t.X)); ok {
			w.access(c, st, rwOf(m), w.line(e), "item", false, "?")
			if m == mRW {
				w.access(c, st, "write", w.line(e), "item", false, "?")
			}
		}
	case *ast.IndexListExpr:
		w.expr(c, t.X, mRead)
		for _, ix := range t.Indices {
			w.expr(c, ix, mRead)
		}
	case *ast.SliceExpr:
		w.expr(c, t.X, mRead)
		if t.Low != nil {
			w.expr(c, t.Low, mRead)
		}
		if t.High != nil {
			w.expr(c, t.High, mRead)
		}
		if t.Max != nil {
			w.expr(c, t.Max, mRead)
		}
	case *ast.CallExpr:
		w.call(c, t, w.line(e))
	case *ast.StarExpr:
		w.expr(c, t.X, mRead) // the dereferenced target is unknown in v0
	case *ast.UnaryExpr:
		w.expr(c, t.X, mRead)
		if t.Op == token.ARROW {
			w.chanop(c, "recv", t.X, w.line(e))
		}
	case *ast.BinaryExpr:
		w.expr(c, t.X, mRead)
		w.expr(c, t.Y, mRead)
	case *ast.KeyValueExpr:
		w.expr(c, t.Value, mRead)
	case *ast.CompositeLit:
		for _, el := range t.Elts {
			w.expr(c, el, mRead)
		}
	case *ast.FuncLit:
		w.literal(c, t)
	case *ast.TypeAssertExpr:
		w.expr(c, t.X, mRead)
	case *ast.ParenExpr:
		w.expr(c, t.X, m)
	case *ast.BasicLit, *ast.ChanType, *ast.FuncType:
		// no access
	}
}

func rwOf(m mode) string {
	if m == mWrite {
		return "write"
	}
	return "read"
}

// ident emits a package-level project variable; locals, params and names
// from other modules are not shared state in v0.
func (w *walker) ident(c *fnctx, id *ast.Ident, m mode) {
	if m == mNone {
		return
	}
	obj, ok := w.info.Uses[id]
	if !ok {
		if d, ok := w.info.Defs[id]; ok {
			obj = d
		}
	}
	v, ok := obj.(*types.Var)
	if !ok || v.Pkg() == nil || v.Parent() != v.Pkg().Scope() || !w.isProject(v.Pkg()) {
		return
	}
	w.access(c, w.varQ(v), rwOf(m), w.line(id), "attribute", true, "?")
	if m == mRW {
		w.access(c, w.varQ(v), "write", w.line(id), "attribute", true, "?")
	}
}

func (w *walker) selector(c *fnctx, s *ast.SelectorExpr, m mode) {
	if m == mNone {
		return
	}
	if id, ok := unparen(s.X).(*ast.Ident); ok {
		if _, ok := w.info.Uses[id].(*types.PkgName); ok {
			// pkg.Var: a package-level variable of a project package
			if obj, ok := w.info.Uses[s.Sel]; ok {
				if v, ok := obj.(*types.Var); ok && v.Pkg() != nil && w.isProject(v.Pkg()) {
					w.access(c, w.varQ(v), rwOf(m), w.line(s), "attribute", true, "?")
					if m == mRW {
						w.access(c, w.varQ(v), "write", w.line(s), "attribute", true, "?")
					}
					return
				}
			}
		}
	}
	w.expr(c, s.X, mRead) // the base is read whatever the selection does
	if m == mWrite || m == mRW {
		// the base of a WRITE is written too, one level (not
		// recursive): writers to sibling leaves (fs.Counts.Ok vs
		// fs.Counts.Fail) meet on the parent, or disjoint-leaf races
		// never pair. Deeper prefixes stay read.
		w.baseWrite(c, s.X, w.line(s))
	}
	if st, ok := w.fieldState(s); ok {
		w.access(c, st, rwOf(m), w.line(s), "attribute", false, "?")
		if m == mRW {
			w.access(c, st, "write", w.line(s), "attribute", false, "?")
		}
		return
	}
	// non-struct selections resolve by sharing scope, else dropped (never global text)
	if st, ok := w.sharedBase(c, s, render(s)); ok {
		w.access(c, st, rwOf(m), w.line(s), "item", false, "?")
		if m == mRW {
			w.access(c, st, "write", w.line(s), "item", false, "?")
		}
	}
}

// baseWrite emits one write on a write-path's direct base: the same
// resolvers the read walk uses (fieldState, sharedBase, package-global
// idents), write-only, never recursive.
func (w *walker) baseWrite(c *fnctx, x ast.Expr, line int) {
	switch t := unparen(x).(type) {
	case *ast.SelectorExpr:
		if st, ok := w.fieldState(t); ok {
			w.access(c, st, "write", line, "attribute", false, "?")
		} else if st, ok := w.sharedBase(c, t, render(t)); ok {
			w.access(c, st, "write", line, "item", false, "?")
		}
	case *ast.Ident:
		if v, ok := w.info.Uses[t].(*types.Var); ok && v.Pkg() != nil &&
			v.Parent() == v.Pkg().Scope() && w.isProject(v.Pkg()) {
			w.access(c, w.varQ(v), "write", line, "attribute", true, "?")
		}
	case *ast.IndexExpr:
		if st, ok := w.sharedBase(c, t.X, render(t.X)); ok {
			w.access(c, st, "write", line, "item", false, "?")
		}
	case *ast.StarExpr:
		w.baseWrite(c, t.X, line) // a deref is transparent, still one level
	}
}

func (w *walker) access(c *fnctx, state, rw string, line int, via string, pub bool, recv string) {
	c.rows["accesses"] = append(c.rows["accesses"].([]map[string]any), map[string]any{
		"state": state, "rw": rw, "line": line, "via": via, "held": c.heldAt(line),
		"construction": false, "sync": false, "volatile": false, "final": false,
		"static": pub, "recv": recv, "value": "?",
	})
}

func unparen(e ast.Expr) ast.Expr {
	for {
		p, ok := e.(*ast.ParenExpr)
		if !ok {
			return e
		}
		e = p.X
	}
}

func isBuiltin(call *ast.CallExpr, name string) bool {
	id, ok := unparen(call.Fun).(*ast.Ident)
	return ok && id.Name == name && id.Obj == nil
}

// render prints an expression as the probe, item states and field types see it:
// values by their root shape, types in Go spelling (so “[]T“, “[N]T“,
// “map[K]V“ and channel syntax survive for the Alloy table).
func render(e ast.Expr) string {
	switch t := unparen(e).(type) {
	case *ast.Ident:
		return t.Name
	case *ast.SelectorExpr:
		return render(t.X) + "." + t.Sel.Name
	case *ast.IndexExpr:
		return render(t.X) + "[...]"
	case *ast.IndexListExpr:
		return render(t.X) + "[...]"
	case *ast.StarExpr:
		return "*" + render(t.X)
	case *ast.CallExpr:
		return render(t.Fun) + "(...)"
	case *ast.ArrayType:
		if t.Len == nil {
			return "[]" + render(t.Elt)
		}
		if lit, ok := unparen(t.Len).(*ast.BasicLit); ok {
			return "[" + lit.Value + "]" + render(t.Elt)
		}
		return "[?]" + render(t.Elt)
	case *ast.MapType:
		return "map[" + render(t.Key) + "]" + render(t.Value)
	case *ast.ChanType:
		switch t.Dir {
		case ast.RECV:
			return "<-chan " + render(t.Value)
		case ast.SEND:
			return "chan<- " + render(t.Value)
		}
		return "chan " + render(t.Value)
	case *ast.FuncType:
		return "func(...)"
	case *ast.StructType:
		return "struct{...}"
	case *ast.InterfaceType:
		return "interface{...}"
	case *ast.Ellipsis:
		return "..." + render(t.Elt)
	case *ast.BasicLit:
		if len(t.Value) > 40 {
			return t.Value[:40] + "..."
		}
		return t.Value
	}
	return "?"
}
