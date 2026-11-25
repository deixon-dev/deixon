package nc;

class Counter {
    long n;

    void bump() {
        long v = n;
        n = v + 1;
    }
}
