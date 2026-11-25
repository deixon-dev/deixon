package recvalias

type Stats struct {
	Counts struct {
		Ok   int
		Fail int
	}
}

func (s *Stats) Succ() {
	s.Counts.Ok++
}

func (s *Stats) Fail() {
	s.Counts.Fail++
}

func (s *Stats) Poll() {
	go func() {
		s.Counts.Ok++
	}()
}
