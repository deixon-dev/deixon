// DxeLauncher: run a Java main class in this JVM under a deadline and a parent watch, so a
// checker JVM cannot outlive the process that started it.
//
// Usage (checker/process.py builds this line; the jar form is normalised there first):
//
//   java <jvm options> -cp <this-dir>:<application classpath> DxeLauncher
//        <deadline-ms> <main-class> [application args...]
//
// Two daemon threads start before the real main:
//   - the clock halts the JVM (exit 124) when the deadline passes;
//   - the watch blocks on stdin and halts the JVM (exit 125) at end of input.
//
// checker/process.py gives a watched JVM a stdin pipe that it never writes to, so the pipe reaches
// end of input when the parent dies by any means, SIGKILL included. That is the parent-death
// signal macOS does not have. A command that is not a JVM gets the same two guards from the
// supervisor embedded in checker/process.py.
//
// The real main is invoked reflectively, so TLC, SANY, Alloy and the Java extractor run unchanged
// in this JVM. A jar's manifest Main-Class is read in Python and passed here as <main-class>; the
// jar itself is on the classpath, so resources resolve as they would under `java -jar`.
public final class DxeLauncher {

    public static final int DEADLINE_EXIT = 124;
    public static final int PARENT_GONE_EXIT = 125;

    private DxeLauncher() {
    }

    public static void main(String[] raw) {
        if (raw.length < 2) {
            System.err.println("usage: DxeLauncher <deadline-ms> <main-class> [args...]");
            Runtime.getRuntime().halt(2);
        }
        long deadlineMs;
        try {
            deadlineMs = Long.parseLong(raw[0]);
        } catch (NumberFormatException e) {
            System.err.println("DxeLauncher: bad deadline " + raw[0]);
            Runtime.getRuntime().halt(2);
            return;
        }
        String mainClass = raw[1];
        String[] appArgs = new String[raw.length - 2];
        System.arraycopy(raw, 2, appArgs, 0, appArgs.length);

        Thread watch = new Thread(DxeLauncher::watchParent, "dxe-parent-watch");
        watch.setDaemon(true);
        watch.start();

        if (deadlineMs > 0) {
            Thread clock = new Thread(() -> watchDeadline(deadlineMs), "dxe-deadline");
            clock.setDaemon(true);
            clock.start();
        }

        try {
            Class<?> app = Class.forName(mainClass);
            app.getMethod("main", String[].class).invoke(null, (Object) appArgs);
        } catch (ClassNotFoundException | NoClassDefFoundError e) {
            // The JVM's own wording, so a caller that recognises a jar it cannot load keeps working.
            System.err.println("Error: Could not find or load main class " + mainClass);
            Runtime.getRuntime().halt(1);
        } catch (java.lang.reflect.InvocationTargetException e) {
            Throwable cause = e.getCause() == null ? e : e.getCause();
            cause.printStackTrace();
            Runtime.getRuntime().halt(1);
        } catch (Throwable t) {
            t.printStackTrace();
            Runtime.getRuntime().halt(1);
        }
    }

    private static void watchDeadline(long millis) {
        long end = System.nanoTime() + millis * 1_000_000L;
        while (true) {
            long left = end - System.nanoTime();
            if (left <= 0) {
                break;
            }
            try {
                Thread.sleep(Math.min(left / 1_000_000L, 1000L));
            } catch (InterruptedException e) {
                return;
            }
        }
        System.err.println("[deixon] deadline reached");
        System.err.flush();
        Runtime.getRuntime().halt(DEADLINE_EXIT);
    }

    private static void watchParent() {
        try {
            java.io.InputStream in = System.in;
            byte[] buf = new byte[256];
            while (in.read(buf) != -1) {
                // The parent never writes; any byte is ignored and the loop keeps waiting.
            }
        } catch (Exception ignored) {
            // A closed or broken stdin means the same thing as end of input.
        }
        Runtime.getRuntime().halt(PARENT_GONE_EXIT);
    }
}
