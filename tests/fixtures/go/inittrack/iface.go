package inittrack

import "errors"

// Interface-named constructors: binding resolves from the composite literal
// at the return site. R-quiet by design (no variant pairs, no divisions, no
// field comparisons), so the real-index candidate test stays unchanged.

type IStore interface {
	Put(k string, v int)
}

type memStore struct {
	items map[string]int
	total int
	ready bool
	seen  int
}

func NewIStore(seed int) (IStore, error) {
	if seed < 0 {
		return nil, errors.New("bad seed")
	}
	s := &memStore{total: 0}
	s.items = map[string]int{}
	t := new(memStore)
	t.seen = 1
	func() {
		s.ready = true
	}()
	return s, nil
}

func (s *memStore) Put(k string, v int) {
	s.items[k] = v
}

func (s *memStore) Wipe() {
	s.total = 0
}

type ICache interface {
	Get(k string) int
}

type memCache struct {
	values map[string]int
}

func NewICache() ICache {
	return memCache{values: map[string]int{}}
}

func (c memCache) Get(k string) int {
	return c.values[k]
}

type AltStore interface {
	Put(k string, v int)
}

type Conv struct {
	items map[string]int
}

func NewConv() *Conv {
	return &Conv{}
}

func NewAltConv() AltStore {
	return &Conv{}
}

func (c *Conv) Put(k string, v int) {
	c.items[k] = v
}

type IA interface {
	Run()
}

type IB interface {
	Run()
}

type Ambig struct {
	n int
}

func NewA() IA {
	return &Ambig{n: 1}
}

func NewB() IB {
	return &Ambig{n: 2}
}

func (a *Ambig) Run() {
	a.n++
}

type SoloStore interface {
	Run()
}

type Solo struct {
	n int
}

func NewSolo() (s SoloStore, err error) {
	s = &Solo{}
	return
}

func (s *Solo) Run() {
	s.n++
}

type NStore interface {
	Run()
}

type Neg struct {
	n int
}

func fetchNeg() *Neg {
	return &Neg{}
}

func NewNeg() NStore {
	return fetchNeg()
}

func (n *Neg) Run() {
	n.n++
}

type MStore interface {
	Run()
}

type Mixed struct {
	n int
}

func NewMixed(flag bool, other MStore) (r MStore, err error) {
	if flag {
		return &Mixed{n: 1}, nil
	}
	r = other
	return
}

func (m *Mixed) Run() {
	m.n++
}
