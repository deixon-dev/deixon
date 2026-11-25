package fx2;

import fx.Shared;

/** Writes fx.Shared.v from a second package. */
public class Poke {
    public void poke(Shared s) {
        s.v = 2;
    }
}
