package main

import "example.com/xpkg/sub"

func Run() {
	sub.Bump()
	go sub.Bump()
}
