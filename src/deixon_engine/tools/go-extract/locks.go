package main

import (
	"go/ast"
	"go/types"
	"sort"
)

// This file pairs mutex Lock/Unlock calls into held spans per function:
// Lock opens, Unlock closes, defer-Unlock runs to the function end, a
// TryLock in an if condition spans the then-block, and an unpaired Lock
// runs to the function end (the forgotten-Unlock shape).

// collectLocks walks body (never descending into func literals, which own
// their ctx) and returns the held spans, sorted.
func (w *walker) collectLocks(c *fnctx, body *ast.BlockStmt) []span {
	l := &locker{w: w, c: c, pending: map[string]int{}}
	l.block(body, nil)
	var out []span
	out = append(out, l.spans...)
	for lock, start := range l.pending {
		out = append(out, span{lock: lock, start: start, end: c.end})
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].start != out[j].start {
			return out[i].start < out[j].start
		}
		return out[i].lock < out[j].lock
	})
	return out
}

type locker struct {
	w       *walker
	c       *fnctx
	pending map[string]int
	spans   []span
	ifs     []*ast.IfStmt
}

func (l *locker) block(b *ast.BlockStmt, _ *ast.IfStmt) {
	for _, s := range b.List {
		l.stmt(s)
	}
}

func (l *locker) stmt(s ast.Stmt) {
	switch t := s.(type) {
	case *ast.IfStmt:
		l.ifs = append(l.ifs, t)
		ast.Inspect(t.Init, l.node)
		ast.Inspect(t.Cond, l.node)
		l.ifs = l.ifs[:len(l.ifs)-1]
		l.block(t.Body, t)
		if t.Else != nil {
			l.stmt(t.Else)
		}
	case *ast.ForStmt:
		ast.Inspect(t.Init, l.node)
		ast.Inspect(t.Cond, l.node)
		ast.Inspect(t.Post, l.node)
		l.block(t.Body, nil)
	case *ast.RangeStmt:
		ast.Inspect(t.X, l.node)
		l.block(t.Body, nil)
	case *ast.BlockStmt:
		l.block(t, nil)
	case *ast.CaseClause:
		for _, e := range t.List {
			ast.Inspect(e, l.node)
		}
		for _, s := range t.Body {
			l.stmt(s)
		}
	case *ast.CommClause:
		ast.Inspect(t.Comm, l.node)
		for _, s := range t.Body {
			l.stmt(s)
		}
	case *ast.SwitchStmt:
		ast.Inspect(t.Init, l.node)
		ast.Inspect(t.Tag, l.node)
		l.stmt(t.Body)
	case *ast.TypeSwitchStmt:
		ast.Inspect(t.Init, l.node)
		l.stmt(t.Body)
	case *ast.DeferStmt:
		if lock, op := l.lockCall(t.Call); op == "unlock" {
			start, ok := l.pending[lock]
			if !ok {
				start = l.w.line(t.Call)
			}
			delete(l.pending, lock)
			l.spans = append(l.spans, span{lock: lock, start: start, end: l.c.end})
		}
	case *ast.GoStmt:
		// a go statement's call runs elsewhere; its locks are not held here
	case *ast.LabeledStmt:
		l.stmt(t.Stmt)
	default:
		ast.Inspect(s, l.node)
	}
}

// node visits expressions, never descending into func literals.
func (l *locker) node(n ast.Node) bool {
	switch t := n.(type) {
	case nil:
		return false
	case *ast.FuncLit:
		return false
	case *ast.CallExpr:
		if lock, op := l.lockCall(t); op != "" {
			l.apply(lock, op, t)
		}
	}
	return true
}

func (l *locker) apply(lock, op string, call *ast.CallExpr) {
	line := l.w.line(call)
	switch op {
	case "lock":
		if _, ok := l.pending[lock]; !ok {
			l.pending[lock] = line
		}
	case "unlock":
		if start, ok := l.pending[lock]; ok {
			l.spans = append(l.spans, span{lock: lock, start: start, end: line})
			delete(l.pending, lock)
		}
	case "try":
		// a TryLock guarding an if spans the then-block (success only);
		// anywhere else it is a point span
		for i := len(l.ifs) - 1; i >= 0; i-- {
			ifs := l.ifs[i]
			if ifs.Cond.Pos() <= call.Pos() && call.End() <= ifs.Cond.End() {
				l.spans = append(l.spans, span{lock: lock, start: line, end: l.w.endLine(ifs.Body)})
				return
			}
		}
		l.spans = append(l.spans, span{lock: lock, start: line, end: line})
	}
}

// lockCall resolves a Lock/Unlock/TryLock-family call on a sync mutex to
// its lock id and op ("lock", "unlock", "try"), or "" when it is none.
func (l *locker) lockCall(call *ast.CallExpr) (string, string) {
	sel, ok := unparen(call.Fun).(*ast.SelectorExpr)
	if !ok {
		return "", ""
	}
	var op string
	switch sel.Sel.Name {
	case "Lock", "RLock":
		op = "lock"
	case "Unlock", "RUnlock":
		op = "unlock"
	case "TryLock", "TryRLock":
		op = "try"
	default:
		return "", ""
	}
	tv, ok := l.w.info.Types[unparen(sel.X)]
	if !ok {
		return "", ""
	}
	t := tv.Type
	if p, ok := t.(*types.Pointer); ok {
		t = p.Elem()
	}
	n, ok := t.(*types.Named)
	if !ok || n.Obj() == nil || n.Obj().Pkg() == nil || n.Obj().Pkg().Path() != "sync" ||
		(n.Obj().Name() != "Mutex" && n.Obj().Name() != "RWMutex") {
		return "", ""
	}
	return "mutex:" + l.w.lockRoot(l.c, unparen(sel.X)), op
}

// lockRoot names a mutex holder: package vars and struct fields by state,
// the receiver self-anchored, params and locals textually (v0: no aliasing).
func (w *walker) lockRoot(c *fnctx, e ast.Expr) string {
	switch t := unparen(e).(type) {
	case *ast.Ident:
		if obj, ok := w.info.Uses[t]; ok {
			if v, ok := obj.(*types.Var); ok && v.Pkg() != nil && w.isProject(v.Pkg()) &&
				v.Parent() == v.Pkg().Scope() {
				return w.varQ(v)
			}
		}
		if t.Name == c.recv && c.recv != "" {
			return "self:" + c.recvQ
		}
		if i, ok := c.params[t.Name]; ok {
			return "param:" + c.q + "#" + itoa(i)
		}
		return c.q + "." + t.Name
	case *ast.SelectorExpr:
		if st, ok := w.fieldState(t); ok {
			return st
		}
		return render(t)
	}
	return render(e)
}
