package fx;

import net.jcip.annotations.GuardedBy;
import net.jcip.annotations.ThreadSafe;

/** V2 P2 fixture: JCIP contracts by single-type import. */
@ThreadSafe
public class Guarded {
    @GuardedBy("this")
    private int count;

    @GuardedBy(value = "this")
    public void bump() {
        synchronized (this) {
            count++;
        }
    }

    public int read() {
        synchronized (this) {
            return count;
        }
    }
}
