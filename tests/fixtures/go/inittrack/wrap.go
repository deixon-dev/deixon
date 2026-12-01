package inittrack

// Embedded fields resolve by their type name; writes through them hit the first segment.
type Inner struct {
	n int
}

func NewInner() *Inner {
	return &Inner{n: 0}
}

func (i *Inner) Set(n int) {
	i.n = n
}

type Wrap struct {
	Inner
	name string
}

func NewWrap() *Wrap {
	return &Wrap{name: "w"}
}

func (w *Wrap) Touch() {
	w.Inner.n = 1
	w.name = "x"
}
