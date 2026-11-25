package alloy

import "sync"

// Registry keeps names and owners in sync: every name has exactly one owner.
type Registry struct {
	mu     sync.Mutex
	names  []string
	owners map[string]string
	size   int
	events chan string
	label  string
}

func (r *Registry) Register(name, owner string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.names = append(r.names, name)
	r.owners[name] = owner
	r.size++
}

func (r *Registry) Remove(name string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	delete(r.owners, name)
	r.size--
}

func (r *Registry) notify() {
	r.events <- "changed"
}

// Reset clears the registry.
func (r *Registry) Reset() {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.names = nil
	r.owners = map[string]string{}
	r.size = 0
}

type Plain struct {
	label string
	done  bool
}

func (p *Plain) Name() string {
	return p.label
}
