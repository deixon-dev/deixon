package main

import (
	"go/ast"
	"go/token"
	"go/types"
	"strings"
)

// This file resolves calls and states against type information: project
// targets become exact q names (Go has no overloading), everything else an
// ext row or unresolved.

func (w *walker) isProject(tp *types.Package) bool {
	_, ok := w.dirOfPkg(tp)
	return ok
}

// pkgQual is the dotted qualifier of a project package's dir.
func (w *walker) pkgQual(tp *types.Package) string {
	q := qual(w.dirFor(tp))
	if q != "" {
		q += "."
	}
	return q
}

func (w *walker) varQ(v *types.Var) string {
	return w.pkgQual(v.Pkg()) + v.Name()
}

// rootIdent is the leftmost identifier of an expression, or nil.
func rootIdent(e ast.Expr) *ast.Ident {
	e = unparen(e)
	for {
		switch t := e.(type) {
		case *ast.Ident:
			return t
		case *ast.SelectorExpr:
			e = unparen(t.X)
		case *ast.IndexExpr:
			e = unparen(t.X)
		case *ast.IndexListExpr:
			e = unparen(t.X)
		case *ast.StarExpr:
			e = unparen(t.X)
		default:
			return nil
		}
	}
}

// sharedBase resolves an item/selector base expression to its state key.
// Package-level project state keys globally; parameters key by function
// and captured locals (defined outside this function) by top function, so
// two functions' locals never collide; own locals and unknowns are dropped
// (a per-invocation cell cannot race across goroutines). Bare locals
// used to key globally ("ret" in six functions paired as one state).
// Receivers key by receiver TYPE (not by function): methods of one
// type share the receiver object, so Fail/Succ paths on fs.Counts meet
// again (a per-function scope would dissolve them).
func (w *walker) sharedBase(c *fnctx, e ast.Expr, text string) (string, bool) {
	id := rootIdent(e)
	if id == nil {
		return "", false
	}
	obj, ok := w.info.Uses[id]
	if !ok {
		obj, ok = w.info.Defs[id]
	}
	if _, ok := obj.(*types.PkgName); ok {
		if sel, ok := unparen(e).(*ast.SelectorExpr); ok {
			if o, ok := w.info.Uses[sel.Sel]; ok {
				if v, ok := o.(*types.Var); ok && v.Pkg() != nil && w.isProject(v.Pkg()) {
					return w.varQ(v), true
				}
			}
		}
		return "", false
	}
	v, ok := obj.(*types.Var)
	if !ok || v.Pkg() == nil {
		return "", false
	}
	if w.isProject(v.Pkg()) && v.Parent() == v.Pkg().Scope() {
		// package-qualified, like every other global path:
		// bare text lets same-named globals in different packages pair.
		return w.pkgQual(v.Pkg()) + text, true
	}
	// params first: a closure parameter shadowing the receiver name is the
	// parameter (the innermost binding), never the receiver.
	if _, ok := c.params[id.Name]; ok {
		return c.q + ":" + text, true
	}
	if c.recvVar != nil && v == c.recvVar {
		return c.recvQ + recvTail(text, id.Name), true
	}
	if v.Parent() != v.Pkg().Scope() {
		pos := w.p.Fset.Position(v.Pos())
		rel := slashRel(w.m.root, pos.Filename)
		if rel == c.rel && (pos.Line < c.start || pos.Line > c.end) {
			top := c.q
			if i := strings.Index(top, "$func@"); i >= 0 {
				top = top[:i]
			}
			return top + ":" + text, true
		}
	}
	return "", false
}

// recvTail is the path below a receiver root, dotted for the key:
// ".Counts.Success" for fs.Counts.Success (and (*fs).Counts.Success);
// "" for the bare root (a map/slice-typed receiver indexed itself).
func recvTail(text, name string) string {
	rest := strings.TrimLeft(text, "*")
	if rest == name || strings.HasPrefix(rest, name+"[") {
		return ""
	}
	if tail, ok := strings.CutPrefix(rest, name+"."); ok {
		return "." + tail
	}
	return ":" + text // unreachable: the root is render's leftmost ident
}

// fieldState resolves s.X.Sel to <StructQ>.<field> when the base is a named
// project struct, reporting false otherwise.
func (w *walker) fieldState(s *ast.SelectorExpr) (string, bool) {
	tv, ok := w.info.Types[unparen(s.X)]
	if !ok {
		return "", false
	}
	t := tv.Type
	if p, ok := t.(*types.Pointer); ok {
		t = p.Elem()
	}
	n, ok := t.(*types.Named)
	if !ok || n.Obj() == nil || n.Obj().Pkg() == nil || !w.isProject(n.Obj().Pkg()) {
		return "", false
	}
	if _, ok := n.Underlying().(*types.Struct); !ok {
		return "", false
	}
	return w.pkgQual(n.Obj().Pkg()) + n.Obj().Name() + "." + s.Sel.Name, true
}

func (w *walker) call(c *fnctx, call *ast.CallExpr, line int) {
	status, targets, method, rtype := w.resolveCall(call)
	for _, e := range callArgs(call) {
		w.expr(c, e, mRead)
	}
	if status == "convert" {
		return // a type conversion reads its operand but calls nothing
	}
	switch f := unparen(call.Fun).(type) {
	case *ast.SelectorExpr:
		w.expr(c, f.X, mRead)
	case *ast.Ident:
		// a func value held in a variable is read by calling it
		if _, isFunc := w.funcValue(f); isFunc {
			w.expr(c, f, mRead)
		}
	}
	switch status {
	case "proj":
		w.m.resolved++
	case "ext":
		w.m.external++
	default:
		w.m.unres++
	}
	var args []string
	var argtexts []string
	for _, e := range callArgs(call) {
		args = append(args, w.value(c, e))
		argtexts = append(argtexts, render(e))
	}
	if args == nil {
		args = []string{}
	}
	if argtexts == nil {
		argtexts = []string{}
	}
	c.rows["calls"] = append(c.rows["calls"].([]map[string]any), map[string]any{
		"status": status, "targets": targets, "held": c.heldAt(line), "line": line,
		"text": w.text(call, line), "recv": "?", "method": method, "rtype": rtype, "args": args,
		"argtexts": argtexts,
	})
	// close(ch): a channel op as well as a call
	if id, ok := unparen(call.Fun).(*ast.Ident); ok && id.Name == "close" && len(call.Args) == 1 {
		if _, ok := w.info.Uses[id].(*types.Builtin); ok || id.Obj == nil {
			w.chanop(c, "close", call.Args[0], line)
		}
	}
}

func callArgs(call *ast.CallExpr) []ast.Expr {
	if call.Ellipsis.IsValid() && len(call.Args) > 0 {
		return call.Args // f(s...) still reads s
	}
	return call.Args
}

// funcValue reports whether id names something called as a value (not a
// declared func or a builtin).
func (w *walker) funcValue(id *ast.Ident) (types.Object, bool) {
	obj, ok := w.info.Uses[id]
	if !ok {
		return nil, false
	}
	if _, ok := obj.(*types.Func); ok {
		return nil, false
	}
	if _, ok := obj.(*types.Builtin); ok {
		return nil, false
	}
	return obj, true
}

// resolveCall maps a call to (status, targets, method, rtype): exact project
// q names for resolved project calls, an ext row for builtins and foreign
// calls, unresolved when nothing is known.
func (w *walker) resolveCall(call *ast.CallExpr) (string, []string, string, string) {
	targets := []string{}
	switch f := unparen(call.Fun).(type) {
	case *ast.Ident:
		obj, ok := w.info.Uses[f]
		if !ok {
			if f.Obj == nil {
				return "ext", targets, f.Name, ""
			}
			return "unresolved", targets, f.Name, ""
		}
		if _, ok := obj.(*types.TypeName); ok {
			return "convert", targets, "", ""
		}
		if _, ok := obj.(*types.Builtin); ok {
			return "ext", targets, obj.Name(), ""
		}
		if fn, ok := obj.(*types.Func); ok {
			if fn.Pkg() != nil && w.isProject(fn.Pkg()) && fn.Type() != nil {
				if sig, ok := fn.Type().(*types.Signature); ok && sig.Recv() == nil {
					return "proj", []string{w.pkgQual(fn.Pkg()) + fn.Name()}, fn.Name(), ""
				}
			}
			if fn.Pkg() == nil {
				return "unresolved", targets, fn.Name(), ""
			}
			return "ext", targets, fn.Name(), fn.Pkg().Path()
		}
		return "unresolved", targets, "", ""
	case *ast.SelectorExpr:
		sel, ok := w.info.Selections[f]
		if !ok {
			// a package-qualified func: pkg.F()
			if obj, ok := w.info.Uses[f.Sel]; ok {
				if _, ok := obj.(*types.TypeName); ok {
					return "convert", targets, "", ""
				}
				if _, ok := obj.(*types.Builtin); ok {
					return "ext", targets, obj.Name(), ""
				}
				if fn, ok := obj.(*types.Func); ok && fn.Pkg() != nil {
					if w.isProject(fn.Pkg()) {
						return "proj", []string{w.pkgQual(fn.Pkg()) + fn.Name()}, fn.Name(), ""
					}
					return "ext", targets, fn.Name(), fn.Pkg().Path()
				}
			}
			return "unresolved", targets, f.Sel.Name, ""
		}
		fn, ok := sel.Obj().(*types.Func)
		if !ok {
			return "unresolved", targets, f.Sel.Name, ""
		}
		recv := sel.Recv()
		if p, ok := recv.(*types.Pointer); ok {
			recv = p.Elem()
		}
		if n, ok := recv.(*types.Named); ok && n.Obj() != nil && n.Obj().Pkg() != nil &&
			w.isProject(n.Obj().Pkg()) {
			recvQ := w.pkgQual(n.Obj().Pkg()) + n.Obj().Name()
			return "proj", []string{recvQ + "." + fn.Name()}, fn.Name(), ""
		}
		return "ext", targets, fn.Name(), types.TypeString(recv, nil)
	}
	return "unresolved", targets, "", ""
}

func (w *walker) go_(c *fnctx, g *ast.GoStmt) {
	line := w.line(g)
	w.call(c, g.Call, line)
	targets := []string{}
	if lit, ok := unparen(g.Call.Fun).(*ast.FuncLit); ok {
		targets = []string{w.literal(c, lit)}
	} else {
		status, ts, _, _ := w.resolveCall(g.Call)
		if status == "proj" {
			targets = ts
		}
	}
	w.m.starts = append(w.m.starts, map[string]any{
		"kind": "thread", "targets": targets, "function": c.q, "file": c.rel,
		"line": line, "text": w.text(g, line), "api": "go", "workers": nil, "executor": "",
	})
}

func (w *walker) chanop(c *fnctx, kind string, ch ast.Expr, line int) {
	op := map[string]any{
		"function": c.q, "line": line, "kind": kind, "value": render(ch),
	}
	if w.deferred > 0 {
		op["defer"] = true // it runs at the function's return (defer), not at this line
	}
	w.m.chanops = append(w.m.chanops, op)
}

// value renders an argument as the pipeline's value vocabulary: new: for a
// fresh project struct, call: for a resolved project call, param: for the
// current function's parameters, self: for its receiver, field: for a struct
// field load, null for nil, else "?".
func (w *walker) value(c *fnctx, e ast.Expr) string {
	switch t := unparen(e).(type) {
	case *ast.Ident:
		if t.Name == "nil" {
			return "null"
		}
		if t.Name == c.recv && c.recv != "" {
			return "self:" + c.recvQ
		}
		if i, ok := c.params[t.Name]; ok {
			return "param:" + c.q + "#" + itoa(i)
		}
		if obj, ok := w.info.Uses[t]; ok {
			if v, ok := obj.(*types.Var); ok && v.Pkg() != nil && w.isProject(v.Pkg()) &&
				v.Parent() == v.Pkg().Scope() {
				return "field:" + w.varQ(v)
			}
		}
		return "?"
	case *ast.SelectorExpr:
		if st, ok := w.fieldState(t); ok {
			return "field:" + st
		}
		return "?"
	case *ast.CallExpr:
		if id, ok := unparen(t.Fun).(*ast.Ident); ok && id.Name == "new" && len(t.Args) == 1 {
			if q, ok := w.newTarget(t.Args[0]); ok {
				return "new:" + q + "@" + c.rel + ":" + itoa(w.line(e))
			}
		}
		status, targets, _, _ := w.resolveCall(t)
		if status == "proj" && len(targets) == 1 {
			return "call:" + targets[0]
		}
		return "?"
	case *ast.UnaryExpr:
		if t.Op == token.AND {
			if comp, ok := unparen(t.X).(*ast.CompositeLit); ok {
				if q, ok := w.newTarget(comp.Type); ok {
					return "new:" + q + "@" + c.rel + ":" + itoa(w.line(e))
				}
			}
		}
		return "?"
	}
	return "?"
}

// newTarget resolves a type expression to a project struct q.
func (w *walker) newTarget(e ast.Expr) (string, bool) {
	tv, ok := w.info.Types[unparen(e)]
	if !ok {
		return "", false
	}
	t := tv.Type
	if p, ok := t.(*types.Pointer); ok {
		t = p.Elem()
	}
	n, ok := t.(*types.Named)
	if !ok || n.Obj() == nil || n.Obj().Pkg() == nil || !w.isProject(n.Obj().Pkg()) {
		return "", false
	}
	if _, ok := n.Underlying().(*types.Struct); !ok {
		return "", false
	}
	return w.pkgQual(n.Obj().Pkg()) + n.Obj().Name(), true
}

// text renders one source line's slice as the row's snippet, capped.
func (w *walker) text(n ast.Node, line int) string {
	lines, ok := w.m.sources[slashRel(w.m.root, w.p.Fset.Position(n.Pos()).Filename)]
	if !ok || line < 1 || line > len(lines) {
		return ""
	}
	s := strings.TrimSpace(lines[line-1])
	if len(s) > 120 {
		s = s[:120]
	}
	return s
}

func itoa(i int) string {
	if i == 0 {
		return "0"
	}
	var b [8]byte
	p := len(b)
	for i > 0 {
		p--
		b[p] = byte('0' + i%10)
		i /= 10
	}
	return string(b[p:])
}
