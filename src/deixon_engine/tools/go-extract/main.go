// Command dx-go-extract is deixon's Go extractor.
//
//	dx-go-extract <root>
//
// writes the raw layer of the dxfacts contract (dxfacts_raw v1) for the Go
// sources under the root to stdout: files, structs with their fields,
// functions with their calls, accesses and lock acquisitions, and goroutine
// starts. Everything is sorted, so two runs over one tree give identical
// bytes. Dot-directories, vendor/ and testdata/ directories, and *_test.go
// files are left out.
//
// Loading is offline (GOPROXY=off, GOWORK=off, -mod=readonly): missing
// modules degrade to per-package error rows, never a crash and never a
// fetch. Every go.mod under the root loads, one ./... per module in
// sorted order; a nested module that fails outright is named in
// module_errors (omitted when empty) and its files carry the error.
package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"go/types"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"golang.org/x/tools/go/packages"
)

const rawVersion = 2 // +vars (package-level vars as symbol rows)

// loadMode is typed syntax without dependency syntax: types of imported
// packages come from export data, so no dependency source is read.
const loadMode = packages.NeedName | packages.NeedFiles | packages.NeedSyntax |
	packages.NeedTypes | packages.NeedTypesInfo

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: dx-go-extract <root>")
		os.Exit(2)
	}
	root, err := filepath.Abs(os.Args[1])
	if err != nil {
		fatal(err)
	}
	doc, err := extract(root)
	if err != nil {
		fatal(err)
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(doc); err != nil {
		fatal(err)
	}
	os.Stdout.Write(buf.Bytes())
}

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "dx-go-extract:", err)
	os.Exit(1)
}

// excluded reports whether rel (a root-relative slash path, "" for the root
// itself) is left out of the walk: dot-directories, vendor/ and testdata/.
func excluded(rel string) bool {
	for _, part := range strings.Split(rel, "/") {
		if part != "" && part != "." && strings.HasPrefix(part, ".") {
			return true
		}
		if part == "vendor" || part == "testdata" {
			return true
		}
	}
	return false
}

// goFiles walks the root for enumeration: every *.go file outside excluded
// directories, except *_test.go files, sorted.
func goFiles(root string) ([]string, error) {
	var out []string
	err := filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil {
			return nil // unreadable: left out, like the Java walk's filters
		}
		rel, _ := filepath.Rel(root, path)
		if rel == "." {
			rel = ""
		}
		rel = filepath.ToSlash(rel)
		if d.IsDir() {
			if rel != "" && excluded(rel) {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(d.Name(), ".go") || strings.HasSuffix(d.Name(), "_test.go") {
			return nil
		}
		if excluded(filepath.ToSlash(filepath.Dir(rel))) {
			return nil
		}
		out = append(out, path)
		return nil
	})
	sort.Strings(out)
	return out, err
}

// loadEnv is the offline environment every package load runs under:
// no module fetches, no workspace redirects, never mutate go.mod, and no
// toolchain switching (a tree needing a newer toolchain fails fast with its
// requirement named, instead of downloading one mid-load).
func loadEnv() []string {
	return append(os.Environ(), "GOPROXY=off", "GOWORK=off", "GOFLAGS=-mod=readonly", "GOTOOLCHAIN=local")
}

// moduleDirs lists every Go module under the root: the root itself when it
// holds go.mod, plus every nested dir holding go.mod outside excluded
// directories (vendor/ copies of dependencies must never load as project
// code). Sorted root-relative slash paths, "" for the root. A tree
// can hold a dozen modules; ./... in the root alone skips them all.
func moduleDirs(root string) []string {
	var out []string
	_ = filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		rel, _ := filepath.Rel(root, path)
		if rel == "." {
			rel = ""
		}
		rel = filepath.ToSlash(rel)
		if d.IsDir() {
			if rel != "" && excluded(rel) {
				return filepath.SkipDir
			}
			if _, serr := os.Stat(filepath.Join(path, "go.mod")); serr == nil {
				out = append(out, rel)
			}
			return nil
		}
		return nil
	})
	sort.Strings(out)
	return out
}

// moduleError is a nested module whose load failed outright (a degraded
// module still returns its packages with per-file errors instead).
type moduleError struct {
	module string
	err    error
}

// loadTree loads the root's packages: ./... per Go module, else ./...
// for a workspace tree, else one "." load per directory holding Go files
// (ad-hoc packages). A failed nested module is reported and skipped; a
// failed ROOT load stays fatal for hard errors, and degrades to error
// rows + a module_errors marker when it silently loads nothing.
func loadTree(root string, files []string) ([]*packages.Package, []moduleError, error) {
	if mods := moduleDirs(root); len(mods) > 0 {
		var pkgs []*packages.Package
		var failed []moduleError
		for _, m := range mods {
			ps, err := loadPatterns(filepath.Join(root, m), []string{"./..."}, nil)
			if err != nil {
				if m == "" {
					return nil, nil, err
				}
				failed = append(failed, moduleError{module: m, err: err})
				continue
			}
			if !anyGoFiles(ps) {
				// silent-empty: an unresolvable module graph (or total
				// build-constraint exclusion) yields no packages and no
				// hard error (go list -e prints nothing). A module with
				// Go files of its own that loads nothing is named, never
				// silent; a test-only module, or a pure-umbrella root,
				// is legitimately empty. Even the root degrades (never
				// a crash): pipelines keep running on the error
				// rows + module_errors marker.
				if n := countModuleFiles(root, m, mods, files); n > 0 {
					failed = append(failed, moduleError{module: m, err: fmt.Errorf(
						"no packages loaded for %d Go file(s)", n)})
				}
				continue
			}
			pkgs = append(pkgs, ps...)
		}
		return pkgs, failed, nil
	}
	if _, err := os.Stat(filepath.Join(root, "go.work")); err == nil {
		ps, err := loadPatterns(root, []string{"./..."}, nil)
		return ps, nil, err
	}
	dirs := map[string]bool{}
	for _, f := range files {
		dirs[filepath.Dir(f)] = true
	}
	var pkgs []*packages.Package
	for _, d := range sortedKeys(dirs) {
		// pre-module trees (no go.mod): GOPATH mode, one directory at a
		// time. GO111MODULE=off is deprecated upstream; when it goes,
		// these trees degrade to loader errors instead of loading.
		ps, err := loadPatterns(d, []string{"."}, []string{"GO111MODULE=off"})
		if err != nil {
			return nil, nil, err
		}
		pkgs = append(pkgs, ps...)
	}
	return pkgs, nil, nil
}

// anyGoFiles reports whether a load returned any package with Go files.
func anyGoFiles(ps []*packages.Package) bool {
	for _, p := range ps {
		if len(p.GoFiles) > 0 {
			return true
		}
	}
	return false
}

// countModuleFiles counts the enumerated (non-test) Go files a module owns:
// under its dir but not under any deeper nested module (whose files are
// that module's, never the parent's).
func countModuleFiles(root, mod string, mods []string, files []string) int {
	under := func(rel, dir string) bool {
		return dir == "" || rel == dir || strings.HasPrefix(rel, dir+"/")
	}
	n := 0
	for _, abs := range files {
		rel := slashRel(root, abs)
		if !under(rel, mod) {
			continue
		}
		owned := true
		for _, other := range mods {
			if other != mod && other != "" && under(rel, other) && under(other, mod) {
				owned = false
				break
			}
		}
		if owned {
			n++
		}
	}
	return n
}

func loadPatterns(dir string, patterns []string, extra []string) ([]*packages.Package, error) {
	cfg := &packages.Config{
		Mode:  loadMode,
		Dir:   dir,
		Env:   append(loadEnv(), extra...),
		Tests: false,
	}
	pkgs, err := packages.Load(cfg, patterns...)
	if err != nil {
		return nil, err
	}
	return pkgs, nil
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// model accumulates the document: files, structs, functions, starts, imports
// and the channel side section the alias probe reads.
type model struct {
	root      string
	files     []map[string]any
	classes   []map[string]any
	vars      []map[string]any // package-level vars (name, package, file, line, type, public)
	contracts []map[string]any // doc-comment concurrency contracts
	funcs     map[string]map[string]any
	starts    []map[string]any
	imports   map[string][]string
	typed     []map[string]any
	resolved  int
	external  int
	unres     int
	allocs    []map[string]any
	chanops   []map[string]any
	guards    map[string][]map[string]any // rel -> select guard rows
	sources   map[string][]string         // rel -> lines, for digests
	modFail   []moduleError               // nested modules whose load failed outright
}

func extract(root string) (map[string]any, error) {
	files, err := goFiles(root)
	if err != nil {
		return nil, err
	}
	pkgs, modFailed, err := loadTree(root, files)
	if err != nil {
		return nil, err
	}
	m := &model{
		root:      root,
		files:     []map[string]any{},
		classes:   []map[string]any{},
		vars:      []map[string]any{},
		contracts: []map[string]any{},
		funcs:     map[string]map[string]any{},
		starts:    []map[string]any{},
		imports:   map[string][]string{},
		typed:     []map[string]any{},
		allocs:    []map[string]any{},
		chanops:   []map[string]any{},
		guards:    map[string][]map[string]any{},
		sources:   map[string][]string{},
	}
	// per-file errors from the loader, first one wins per file
	fileErr := map[string]string{}
	remember := func(rel, msg string) {
		if rel == "" {
			return
		}
		if _, ok := fileErr[rel]; !ok {
			fileErr[rel] = msg
		}
	}
	for _, p := range pkgs {
		for _, e := range p.Errors {
			remember(slashRel(root, errorPath(e.Pos)), e.Msg)
		}
		for _, e := range p.TypeErrors {
			remember(slashRel(root, p.Fset.Position(e.Pos).Filename), e.Msg)
		}
	}
	seen := map[string]bool{}
	// sources first: snippets and digests read them during the walk
	for _, abs := range files {
		rel := slashRel(root, abs)
		if data, rerr := os.ReadFile(abs); rerr == nil {
			m.sources[rel] = strings.Split(string(data), "\n")
		}
	}
	// every loaded package's dir, before any walk: cross-package references
	// resolve against the whole tree, not the file's own package.
	// pkgpaths indexes the same dirs by import path: each module
	// loads in its own type universe, so a cross-module reference misses
	// the pointer map and falls back to the path. Assumes consistent
	// replaces (one import path, one dir); modules load in sorted order,
	// so last-wins is deterministic either way.
	pkgdirs := map[*types.Package]string{}
	pkgpaths := map[string]string{}
	for _, p := range pkgs {
		if p.Types == nil || len(p.GoFiles) == 0 {
			continue
		}
		d := slashRel(root, filepath.Dir(p.GoFiles[0]))
		if d == "." {
			d = ""
		}
		pkgdirs[p.Types] = d
		if p.PkgPath != "" && p.PkgPath != "command-line-arguments" {
			pkgpaths[p.PkgPath] = d
		}
	}
	for _, p := range pkgs {
		w := newWalker(m, p, pkgdirs, pkgpaths)
		for _, f := range p.Syntax {
			pos := p.Fset.Position(f.Pos())
			rel := slashRel(root, pos.Filename)
			if rel == "" || excludedDirOf(rel) || strings.HasSuffix(rel, "_test.go") {
				continue
			}
			seen[rel] = true
			w.file(f, rel)
		}
		w.globals(p)
	}
	m.modFail = modFailed
	mods := moduleDirs(root)
	for _, abs := range files {
		rel := slashRel(root, abs)
		pkg := dirOf(rel)
		row := map[string]any{"path": rel, "package": pkg, "error": nil}
		if _, ok := m.sources[rel]; !ok {
			row["error"] = "unreadable"
		} else if msg, ok := fileErr[rel]; ok {
			row["error"] = msg
		} else if msg, ok := modFailFor(rel, mods, modFailed); ok {
			row["error"] = msg
		} else if !seen[rel] {
			row["error"] = "not loaded by go/packages (build constraints or loader limits)"
		}
		m.files = append(m.files, row)
		if _, ok := m.imports[rel]; !ok {
			m.imports[rel] = []string{}
		}
	}
	return m.document(), nil
}

// modFailFor reports the load failure of rel's module, if that module
// failed outright. Ownership is deepest-match: a file under a nested
// module is that module's even when an ancestor failed too, so a loaded
// module's files never carry another module's error.
func modFailFor(rel string, mods []string, failed []moduleError) (string, bool) {
	owner := ""
	for _, m := range mods {
		if m != "" && (rel == m || strings.HasPrefix(rel, m+"/")) && len(m) > len(owner) {
			owner = m
		}
	}
	for _, fe := range failed {
		if fe.module != owner {
			continue
		}
		if owner == "" {
			return "root module failed to load: " + fe.err.Error(), true
		}
		return "module " + owner + " failed to load: " + fe.err.Error(), true
	}
	return "", false
}

// errorPath takes the file from a "path:line:col" loader position, "" when none.
func errorPath(pos string) string {
	if i := strings.Index(pos, ":"); i >= 0 {
		return pos[:i]
	}
	return pos
}

func slashRel(root, abs string) string {
	rel, err := filepath.Rel(root, abs)
	if err != nil {
		return ""
	}
	return filepath.ToSlash(rel)
}

func dirOf(rel string) string {
	if i := strings.LastIndex(rel, "/"); i >= 0 {
		return rel[:i]
	}
	return ""
}

func excludedDirOf(rel string) bool {
	return excluded(dirOf(rel))
}

// qual renders a root-relative dir as the dotted qualifier Java names use:
// "" -> "", "a/b" -> "a.b".
func qual(dir string) string {
	return strings.ReplaceAll(dir, "/", ".")
}

func (m *model) digest(rel string, start, end int) string {
	lines, ok := m.sources[rel]
	if !ok {
		return ""
	}
	var sb strings.Builder
	for i := start; i <= end && i-1 < len(lines); i++ {
		if i >= 1 {
			sb.WriteString(lines[i-1])
			sb.WriteByte('\n')
		}
	}
	sum := sha256.Sum256([]byte(sb.String()))
	return hex.EncodeToString(sum[:])[:16]
}

func (m *model) document() map[string]any {
	sort.Slice(m.files, func(i, j int) bool { return m.files[i]["path"].(string) < m.files[j]["path"].(string) })
	sort.Slice(m.classes, func(i, j int) bool { return m.classes[i]["name"].(string) < m.classes[j]["name"].(string) })
	funcs := make([]map[string]any, 0, len(m.funcs))
	for _, f := range m.funcs {
		sort.Slice(f["calls"].([]map[string]any), func(i, j int) bool {
			a, b := f["calls"].([]map[string]any)[i], f["calls"].([]map[string]any)[j]
			if a["line"] != b["line"] {
				return a["line"].(int) < b["line"].(int)
			}
			return a["text"].(string) < b["text"].(string)
		})
		sort.Slice(f["accesses"].([]map[string]any), func(i, j int) bool {
			a, b := f["accesses"].([]map[string]any)[i], f["accesses"].([]map[string]any)[j]
			if a["line"] != b["line"] {
				return a["line"].(int) < b["line"].(int)
			}
			if a["state"] != b["state"] {
				return a["state"].(string) < b["state"].(string)
			}
			return a["rw"].(string) < b["rw"].(string)
		})
		sort.Slice(f["acquires"].([]map[string]any), func(i, j int) bool {
			a, b := f["acquires"].([]map[string]any)[i], f["acquires"].([]map[string]any)[j]
			if a["line"] != b["line"] {
				return a["line"].(int) < b["line"].(int)
			}
			return a["lock"].(string) < b["lock"].(string)
		})
		funcs = append(funcs, f)
	}
	sort.Slice(funcs, func(i, j int) bool { return funcs[i]["q"].(string) < funcs[j]["q"].(string) })
	sort.Slice(m.vars, func(i, j int) bool { return m.vars[i]["name"].(string) < m.vars[j]["name"].(string) })
	sort.Slice(m.contracts, func(i, j int) bool {
		a, b := m.contracts[i], m.contracts[j]
		if a["target"] != b["target"] {
			return a["target"].(string) < b["target"].(string)
		}
		return a["kind"].(string) < b["kind"].(string)
	})
	sort.Slice(m.starts, func(i, j int) bool {
		a, b := m.starts[i], m.starts[j]
		if a["file"] != b["file"] {
			return a["file"].(string) < b["file"].(string)
		}
		return a["line"].(int) < b["line"].(int)
	})
	sort.Slice(m.allocs, func(i, j int) bool {
		a, b := m.allocs[i], m.allocs[j]
		if a["function"] != b["function"] {
			return a["function"].(string) < b["function"].(string)
		}
		return a["line"].(int) < b["line"].(int)
	})
	sort.Slice(m.chanops, func(i, j int) bool {
		a, b := m.chanops[i], m.chanops[j]
		if a["function"] != b["function"] {
			return a["function"].(string) < b["function"].(string)
		}
		if a["line"] != b["line"] {
			return a["line"].(int) < b["line"].(int)
		}
		return a["kind"].(string) < b["kind"].(string)
	})
	m.sortGuards()
	guards := map[string]any{}
	for rel, rows := range m.guards {
		guards[rel] = rows
	}
	doc := map[string]any{
		"dxfacts_raw": rawVersion,
		"language":   "go",
		"files":      m.files,
		"classes":    m.classes,
		"vars":       m.vars,
		"contracts":  m.contracts,
		"functions":  funcs,
		"starts":     m.starts,
		"typed_args": m.typed,
		"imports":    m.imports,
		"calls": map[string]any{
			"resolved":   m.resolved,
			"external":   m.external,
			"unresolved": m.unres,
		},
		"guards":  guards,
		"defs":    map[string]any{},
		"params":  map[string]any{},
		"args":    map[string]any{},
		"returns": map[string]any{},
		// the alias probe's side section: channel allocs and
		// operations with syntactic values; the facts pipeline ignores it.
		"channels": map[string]any{"allocs": m.allocs, "ops": m.chanops},
	}
	if len(m.modFail) > 0 {
		// omit-empty: single-module documents keep byte-identical bytes.
		rows := make([]map[string]any, 0, len(m.modFail))
		for _, fe := range m.modFail {
			rows = append(rows, map[string]any{"module": fe.module, "error": fe.err.Error()})
		}
		doc["module_errors"] = rows
	}
	return doc
}
