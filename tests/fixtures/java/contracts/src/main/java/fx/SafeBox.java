package fx;

import net.jcip.annotations.ThreadSafe;

/** V2 3c fixture: a caller-only race shape (no thread starts) with a positive contract (saved from demotion). */
@ThreadSafe
public class SafeBox {
    public int n;

    public void bump() {
        n++;
    }

}
