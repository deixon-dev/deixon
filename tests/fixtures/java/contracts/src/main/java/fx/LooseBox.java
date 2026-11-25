package fx;

import net.jcip.annotations.NotThreadSafe;

/** V2 3c fixture: a caller-only race shape (no thread starts) with a negative contract (demoted, claim quoted). */
@NotThreadSafe
public class LooseBox {
    public int n;

    public void bump() {
        n++;
    }

}
