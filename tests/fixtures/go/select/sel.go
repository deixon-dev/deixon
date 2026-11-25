package seltest

import "errors"

type Broker struct {
	stopper chan struct{}
	done    chan struct{}
	out     chan int
	sent    int
	dropped int
}

func errClosed() error {
	return errors.New("already closed")
}

func (bp *Broker) Close() error {
	select {
	case <-bp.stopper:
		return errClosed()
	default:
		close(bp.stopper)
		<-bp.done
	}
	return nil
}

func (bp *Broker) Send(v int) {
	select {
	case bp.out <- v:
		bp.sent++
	default:
		bp.dropped++
	}
}

func plain(x int) int {
	if x > 0 {
		return x
	}
	return -x
}
