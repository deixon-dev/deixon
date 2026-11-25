package fx;

/** A call to a private method declared after its caller. The argument's type is absent from the class path,
 *  so the symbol solver fails and the extractor's own lookup (findMethod) decides, as on Resilience4j. */
public class Later {
    private int x;
    private org.absent.Missing m;

    public void start() {
        new Thread(this::run).start();
    }

    private void run() {
        bump(m);
        notDeclaredAnywhere(m);
    }

    public void set() {
        x = 2;
    }

    private void bump(org.absent.Missing given) {
        x = x + 1;
    }

    /** super.m() names the base's m, never the class's own (skipSelf) */
    public static class Child extends Base {
        int z;
        org.absent.Missing q;

        public void m(org.absent.Missing given) {
            super.m(q);
            z = 1;
        }
    }

    public static class Base {
        int y;

        public void m(org.absent.Missing given) {
            y = 1;
        }
    }
}
