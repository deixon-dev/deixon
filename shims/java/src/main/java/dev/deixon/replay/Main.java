package dev.deixon.replay;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

/**
 * The replayed JVM's entry point.
 *
 * <pre>
 *   Main schedule &lt;harness class&gt; &lt;copies&gt; &lt;thread,thread,...&gt;
 *   Main serial   &lt;harness class&gt; &lt;copies&gt; &lt;thread,thread,...&gt;
 * </pre>
 *
 * <p><b>schedule:</b> every worker starts at once, named by its trace name, and calls {@link #gate()} first. The
 * {@link Controller} holds a breakpoint there and releases the workers in the schedule's order. Run without a
 * controller, the workers run free.
 *
 * <p><b>serial:</b> the workers run one after another in the order given, each to its end.
 *
 * <p>The outcome is printed as lines: {@code DXTHROW <thread> <exception>} for a body that threw, then
 * {@code DXRESULT hold} or {@code DXRESULT fail <message>}.
 */
public final class Main {
    private Main() {}

    /** Where a scheduled worker parks before its body (the controller's breakpoint). */
    public static void gate() {}

    public static void main(String[] args) throws Exception {
        String mode = args[0];
        Harness h = (Harness) Class.forName(args[1]).getDeclaredConstructor().newInstance();
        int copies = Integer.parseInt(args[2]);
        List<String> threads = Arrays.asList(args[3].split(","));
        Object ctx = h.setup(copies);
        Map<String, Runnable> bodies = h.workers(ctx, threads);
        for (String t : threads) {
            if (!bodies.containsKey(t)) {
                throw new IllegalArgumentException("the harness gives no worker for thread " + t);
            }
        }
        List<Thread> started = new ArrayList<>();
        for (String t : threads) {
            Runnable body = bodies.get(t);
            Thread th = new Thread(() -> {
                if (mode.equals("schedule")) {
                    gate();
                }
                try {
                    body.run();
                } catch (Throwable e) {
                    System.out.println("DXTHROW " + t + " " + e.toString().replace('\n', ' '));
                }
            }, t);
            if (mode.equals("serial")) {
                th.start();
                th.join();
            } else {
                started.add(th);
            }
        }
        for (Thread th : started) {
            th.start();
        }
        for (Thread th : started) {
            th.join();
        }
        String broken = h.check(ctx);
        System.out.println(broken == null ? "DXRESULT hold" : "DXRESULT fail " + broken.replace('\n', ' '));
        System.out.flush();
        System.exit(0);       // threads the code under test started must not keep the run alive
    }
}
