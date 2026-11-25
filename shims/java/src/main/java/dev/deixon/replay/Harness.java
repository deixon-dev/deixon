package dev.deixon.replay;

import java.util.List;
import java.util.Map;

/**
 * A reproduction harness for real Java code, the Java form of the Python harness module
 * ({@code deixon_engine.repro}).
 *
 * <p>An implementation has a public no-argument constructor. {@link Main} builds the system once per run, starts one
 * thread per trace thread, and evaluates the property on real state after every thread has finished.
 */
public interface Harness {
    /** Build the real system with {@code copies} in-process copies. */
    Object setup(int copies) throws Exception;

    /** One body per thread the trace names. A body that throws is recorded, and the run goes on. */
    Map<String, Runnable> workers(Object ctx, List<String> threads);

    /** The property, evaluated on real state: a violation message, or {@code null} when it holds. */
    String check(Object ctx) throws Exception;
}
