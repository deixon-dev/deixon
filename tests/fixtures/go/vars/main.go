package main

import "example.com/vars/sub"

var Current = "v1"

func Reload(next string) {
	Current = next
}

func Serve() string {
	return Current + sub.Label
}

func Run() {
	go Reload("v2")
	_ = Serve()
}
