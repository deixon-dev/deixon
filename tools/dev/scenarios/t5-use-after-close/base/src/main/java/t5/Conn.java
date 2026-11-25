package t5;

/** A connection. Sending on a closed one loses the message. */
class Conn {
    boolean closed;
    int sent;

    void send(String message) {
        if (!closed) {
            sent = sent + 1;
        }
    }

    void close() {
        closed = true;
    }
}
