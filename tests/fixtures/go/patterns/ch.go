package patterns

import "sync"

func DoubleClose() {
	ch := make(chan int, 1)
	ch <- 1
	close(ch)
	close(ch)
}

func CloseOnce() {
	ch := make(chan int, 1)
	ch <- 1
	close(ch)
}

func SendAfterClose(flag bool) {
	ch := make(chan int)
	go func() { <-ch }()
	close(ch)
	if flag {
		ch <- 1
	}
}

func SelectLoop(done chan bool, work chan int) {
	for {
		select {
		case <-done:
			return
		case v := <-work:
			_ = v
		}
	}
}

var wg sync.WaitGroup

func worker() {
	defer wg.Done()
}

func LateAdd() {
	go worker()
	wg.Add(1)
}

func EarlyAdd() {
	wg.Add(1)
	go worker()
}

func Balanced() {
	wg.Add(1)
	defer wg.Done()
}

var once sync.Once

func Init() {
	once.Do(func() {})
}

func NestedDo() {
	once.Do(func() {
		once.Do(func() {})
	})
}

func SelectDefault(ch chan int) int {
	select {
	case v := <-ch:
		return v
	default:
		return -1
	}
}
