package starts

var total int

func Add(n int) {
	total += n
}

func Launch() {
	go Add(1)
	go func() {
		total++
	}()
}
