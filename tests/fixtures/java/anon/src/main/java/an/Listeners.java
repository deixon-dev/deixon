package an;

public interface Listeners {
    void accept(String event);

    default void initialized() {
    }

    default Listeners postInitializedOnly() {
        return new Listeners() {
            private volatile boolean ready = false;

            @Override
            public void accept(String event) {
                if (ready) {
                    Listeners.this.accept(event);
                }
            }

            @Override
            public void initialized() {
                ready = true;
                Listeners.this.initialized();
            }
        };
    }
}
