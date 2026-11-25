package main

import (
	"go/ast"
	"go/token"
	"sort"
)

// select guard rows for the select-arm guard check (arms with channels; if/switch deferred).
// Rows mirror Java's guard shape plus group (the select's line, linking arms)
// and comm (recv, send, or "" for default). Arms always emit (even empty:
// the arm's existence is what the select-arm check matches); gov is the arm body span,
// else the case line itself. gov is never clipped: select arms hold no nested
// function that rebinds the channel.
func (w *walker) selectGuards(c *fnctx, t *ast.SelectStmt) {
	group := w.line(t)
	for _, s := range t.Body.List {
		cc, ok := s.(*ast.CommClause)
		if !ok {
			continue
		}
		from, to := w.line(cc), w.endLine(cc)
		if len(cc.Body) > 0 {
			from, to = w.line(cc.Body[0]), w.endLine(cc.Body[len(cc.Body)-1])
		}
		if cc.Comm == nil {
			w.guardRow(c.rel, "select-default", "", from, to, w.line(cc), w.endLine(cc),
				w.text(cc, w.line(cc)), nil, group)
			continue
		}
		chans, isSend := selectChans(cc.Comm)
		if chans == nil {
			continue // malformed arm: silent
		}
		comm := "recv"
		if isSend {
			comm = "send"
		}
		w.guardRow(c.rel, "select", comm, from, to, w.line(cc), w.endLine(cc),
			w.text(cc, w.line(cc)), chans, group)
	}
}

// selectChans: the arm's channels + whether it is a send (else recv); nil when malformed.
func selectChans(comm ast.Stmt) ([]string, bool) {
	switch t := comm.(type) {
	case *ast.SendStmt:
		return []string{render(t.Chan)}, true
	case *ast.ExprStmt:
		if u, ok := unparen(t.X).(*ast.UnaryExpr); ok && u.Op == token.ARROW {
			return []string{render(u.X)}, false
		}
	case *ast.AssignStmt:
		var out []string
		for _, e := range t.Rhs {
			if u, ok := unparen(e).(*ast.UnaryExpr); ok && u.Op == token.ARROW {
				out = append(out, render(u.X))
			}
		}
		if out != nil {
			return out, false
		}
	}
	return nil, false
}

func (w *walker) guardRow(rel, kind, comm string, from, to, line, end int, text string,
	reads []string, group int) {
	if reads == nil {
		reads = []string{}
	}
	w.m.guards[rel] = append(w.m.guards[rel], map[string]any{
		"kind": kind, "polarity": true, "line": line, "end": end,
		"gov": []int{from, to}, "text": text, "reads": reads,
		"calls": []string{}, "group": group, "comm": comm,
	})
}

// sortGuards orders each file's rows (line, end, kind, text); files serialize by sorted key.
func (m *model) sortGuards() {
	for rel := range m.guards {
		rows := m.guards[rel]
		sort.Slice(rows, func(i, j int) bool {
			a, b := rows[i], rows[j]
			if a["line"] != b["line"] {
				return a["line"].(int) < b["line"].(int)
			}
			if a["end"] != b["end"] {
				return a["end"].(int) < b["end"].(int)
			}
			if a["kind"] != b["kind"] {
				return a["kind"].(string) < b["kind"].(string)
			}
			return a["text"].(string) < b["text"].(string)
		})
		m.guards[rel] = rows
	}
}
