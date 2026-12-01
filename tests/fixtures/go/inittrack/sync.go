package inittrack

// R1/R2 ground truth: a variant entry pair, a zero divisor, and the negatives.
type Sync struct {
	est   int
	freq  int
	clock int
	limit int
}

func NewSync() *Sync {
	c := &Sync{est: 1, clock: 0}
	c.freq = 0
	c.limit = 5
	return c
}

func (s *Sync) Connect() {
	s.est = 2
	s.freq = 3
	s.clock = 4
}

func (s *Sync) Connect_file() {
	s.est = 2
	s.freq = 3
}

func (s *Sync) GetClock() int {
	return s.clock + s.est
}

// Same write asymmetry as Connect/Connect_file, but not a variant pair: silent.
func (s *Sync) LoadAll() {
	s.est = 5
	s.freq = 6
	s.clock = 7
}

func (s *Sync) StoreSome() {
	s.est = 5
	s.freq = 6
}

// Writes only through receiver calls; almost-variant name, but no underscore: silent.
func (s *Sync) ConnectAll() {
	s.Connect()
	s.Connect_file()
}

func (s *Sync) Tick() int {
	q := 100 / s.freq
	_ = q
	return q
}

func (s *Sync) SetFreq(f int) {
	s.freq = f
}

// Non-zero default: divided and set, but never zero, so no R2.
func (s *Sync) Use() int {
	q := 100 / s.limit
	_ = q
	return q
}

func (s *Sync) SetLimit(l int) {
	s.limit = l
}

// A local sharing the field's name: neither a write nor a read of it.
func (s *Sync) Shadow() int {
	freq := 3
	return freq + 1
}

// Another instance's fields are not this instance's writes.
func (s *Sync) CopyFrom(o *Sync) {
	o.est = 9
}

// A value receiver reads the same fields.
func (s Sync) Peek() int {
	return s.est
}
