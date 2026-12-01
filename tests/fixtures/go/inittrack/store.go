package inittrack

// Multi-result constructors, builtin mutations, bound-method calls, baseline IIFE.
type Store struct {
	items map[string]int
	seen  []string
	total int
	ready bool
}

func NewStore() (*Store, error) {
	s := &Store{total: 0}
	s.items = map[string]int{}
	func() {
		s.ready = true
	}()
	return s, nil
}

func (s *Store) Put(k string, v int) {
	s.items[k] = v
}

func (s *Store) Drop(k string) {
	delete(s.items, k)
}

func (s *Store) Clear() {
	clear(s.items)
}

func (s *Store) Note(v string) {
	s.seen = append(s.seen, v)
}

func (s *Store) Wipe() {
	s.total = 0
}

func (s *Store) Run() {
	f := s.Put
	f("k", 1)
}
