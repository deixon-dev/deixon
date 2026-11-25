package dev.deixon.replay;

import com.sun.jdi.AbsentInformationException;
import com.sun.jdi.Bootstrap;
import com.sun.jdi.Location;
import com.sun.jdi.Method;
import com.sun.jdi.ReferenceType;
import com.sun.jdi.StackFrame;
import com.sun.jdi.ThreadReference;
import com.sun.jdi.VMDisconnectedException;
import com.sun.jdi.VirtualMachine;
import com.sun.jdi.connect.Connector;
import com.sun.jdi.connect.LaunchingConnector;
import com.sun.jdi.event.BreakpointEvent;
import com.sun.jdi.event.ClassPrepareEvent;
import com.sun.jdi.event.Event;
import com.sun.jdi.event.EventSet;
import com.sun.jdi.event.ThreadDeathEvent;
import com.sun.jdi.event.VMDeathEvent;
import com.sun.jdi.event.VMDisconnectEvent;
import com.sun.jdi.request.BreakpointRequest;
import com.sun.jdi.request.ClassPrepareRequest;
import com.sun.jdi.request.EventRequest;
import com.sun.jdi.request.EventRequestManager;
import com.sun.jdi.request.ThreadDeathRequest;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * The deterministic scheduler for Java threads, the Java form of {@code dxshim.scheduler}. It runs the code
 * under test unchanged: the interleaving points are JDI breakpoints, not markers in the code.
 *
 * <pre>  Controller &lt;config file&gt;</pre>
 *
 * <p>The config has one entry per line: {@code java_home}, {@code classpath}, {@code harness}, {@code copies},
 * {@code threads} (comma-separated), {@code timeout} (seconds), then
 * {@code point <line> <step> <source path>} and {@code step <thread> <step>} lines, the schedule in order. A point's
 * source path ends with the class's package path and source file name ({@code src/main/java/a/b/C.java} names every
 * class compiled from {@code a/b/C.java}, nested ones too).
 *
 * <p>The controller launches {@link Main} in schedule mode in a child JVM. A breakpoint on {@link Main#gate()} parks
 * every worker before its body, and one breakpoint per point (the first code index of that line in each method; a
 * lambda's own method only when the line has no code outside a lambda) parks a worker just before the line runs. Each worker is released from the gate in turn, to its first point. Then
 * each schedule step needs its thread parked at that step: the thread is resumed until it parks again or ends,
 * within the timeout. Afterwards the breakpoints are cleared and every thread runs to its end. Threads the
 * controller did not name run free.
 *
 * <p>A schedule that cannot be followed is printed as {@code DXOUTCOME schedule_error <why>}: the thread is at
 * another step, has ended, or did not park again within the timeout (with its status, a monitor wait among them).
 * A followed schedule is {@code DXOUTCOME ok}, after the child's own {@code DXRESULT} line. Each release is printed as
 * {@code DXPARK <thread> <step>}: where the thread parked next ({@code <end>} when it ended).
 */
public final class Controller {
    static final String GATE = "<gate>";

    private final Map<String, String> parked = new HashMap<>();
    private final Map<String, ThreadReference> refs = new HashMap<>();
    private final Set<String> ended = new HashSet<>();
    private final List<BreakpointRequest> breakpoints = new ArrayList<>();
    private boolean gone;
    private volatile boolean free;        // after the schedule: a late breakpoint event is let go

    private final Set<String> workers;
    private final Map<String, Map<Integer, String>> points;   // source path -> line -> step

    private Controller(Set<String> workers, Map<String, Map<Integer, String>> points) {
        this.workers = workers;
        this.points = points;
    }

    static final class ScheduleError extends Exception {
        ScheduleError(String why) {
            super(why);
        }
    }

    public static void main(String[] args) throws Exception {
        Map<String, String> cfg = new HashMap<>();
        Map<String, Map<Integer, String>> points = new LinkedHashMap<>();
        List<String[]> schedule = new ArrayList<>();
        for (String line : Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8)) {
            if (line.isBlank()) {
                continue;
            }
            String[] w = line.split(" ", 2);
            switch (w[0]) {
                case "point" -> {
                    String[] p = w[1].split(" ", 3);
                    points.computeIfAbsent(p[2], k -> new HashMap<>()).put(Integer.parseInt(p[0]), p[1]);
                }
                case "step" -> schedule.add(w[1].split(" "));
                default -> cfg.put(w[0], w[1]);
            }
        }
        List<String> threads = List.of(cfg.get("threads").split(","));
        double timeout = Double.parseDouble(cfg.getOrDefault("timeout", "5"));
        Controller c = new Controller(new HashSet<>(threads), points);
        PrintStream out = System.out;

        LaunchingConnector lc = Bootstrap.virtualMachineManager().defaultConnector();
        Map<String, Connector.Argument> a = lc.defaultArguments();
        a.get("home").setValue(cfg.get("java_home"));
        a.get("options").setValue("-cp " + cfg.get("classpath"));
        a.get("main").setValue(Main.class.getName() + " schedule " + cfg.get("harness") + " "
                + cfg.getOrDefault("copies", "1") + " " + String.join(",", threads));
        VirtualMachine vm = lc.launch(a);
        Thread pumpOut = pump(vm.process().getInputStream(), out);
        Thread pumpErr = pump(vm.process().getErrorStream(), System.err);

        EventRequestManager erm = vm.eventRequestManager();
        ClassPrepareRequest gate = erm.createClassPrepareRequest();
        gate.addClassFilter(Main.class.getName());
        Set<String> names = new HashSet<>();
        for (String src : points.keySet()) {
            names.add(Path.of(src).getFileName().toString());
        }
        List<ClassPrepareRequest> prepares = new ArrayList<>(List.of(gate));
        for (String n : names) {
            ClassPrepareRequest cp = erm.createClassPrepareRequest();
            cp.addSourceNameFilter(n);
            prepares.add(cp);
        }
        for (ClassPrepareRequest cp : prepares) {
            cp.setSuspendPolicy(EventRequest.SUSPEND_EVENT_THREAD);
            cp.enable();
        }
        for (ReferenceType rt : vm.allClasses()) {
            c.arm(erm, rt);
        }
        ThreadDeathRequest td = erm.createThreadDeathRequest();
        td.setSuspendPolicy(EventRequest.SUSPEND_NONE);
        td.enable();

        Thread events = new Thread(() -> c.events(vm), "dx-events");
        events.setDaemon(true);
        events.start();
        vm.resume();

        String outcome;
        try {
            c.follow(threads, schedule, timeout);
            c.finish();
            c.awaitGone((long) (timeout * 4000) + 10_000);
            outcome = c.gone ? "ok" : "schedule_error the threads did not end after the schedule";
        } catch (ScheduleError e) {
            outcome = "schedule_error " + e.getMessage();
        }
        if (!c.gone) {
            try {
                vm.exit(3);
            } catch (Exception ignored) {
                // already gone
            }
        }
        pumpOut.join(5000);
        pumpErr.join(5000);
        out.println("DXOUTCOME " + outcome);
        out.flush();
        System.exit(0);
    }

    private static Thread pump(InputStream in, PrintStream to) {
        Thread t = new Thread(() -> {
            try (BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
                String line;
                while ((line = r.readLine()) != null) {
                    to.println(line);
                }
            } catch (IOException ignored) {
                // the child is gone
            }
        });
        t.setDaemon(true);
        t.start();
        return t;
    }

    /** Breakpoints for a class as it loads: the gate, or the first code index of each point line in each method. */
    private void arm(EventRequestManager erm, ReferenceType rt) {
        if (rt.name().equals(Main.class.getName())) {
            for (Method m : rt.methodsByName("gate")) {
                add(erm, m.location(), GATE);
            }
            return;
        }
        String src;
        try {
            int dot = rt.name().lastIndexOf('.');
            src = (dot < 0 ? "" : rt.name().substring(0, dot).replace('.', '/') + "/") + rt.sourceName();
        } catch (AbsentInformationException x) {
            return;
        }
        Map<Integer, String> lines = new HashMap<>();
        for (Map.Entry<String, Map<Integer, String>> p : points.entrySet()) {
            if (p.getKey().equals(src) || p.getKey().endsWith("/" + src)) {
                lines.putAll(p.getValue());
            }
        }
        for (Map.Entry<Integer, String> e : lines.entrySet()) {
            List<Location> locs;
            try {
                locs = rt.locationsOfLine(e.getKey());
            } catch (AbsentInformationException x) {
                throw new IllegalStateException(rt.name() + " has no line information: compile it with -g", x);
            }
            // a lambda on the line is a method of its own: the line runs in its enclosing method, and parking in the
            // lambda as well would stop the thread twice for one step (e.g. stateTransition(HALF_OPEN, s -> ...))
            boolean plain = locs.stream().anyMatch(l -> !lambda(l.method()));
            Map<Method, Location> first = new HashMap<>();
            for (Location l : locs) {
                if (!plain || !lambda(l.method())) {
                    first.merge(l.method(), l, (p, q) -> p.codeIndex() <= q.codeIndex() ? p : q);
                }
            }
            for (Location l : first.values()) {
                add(erm, l, e.getValue());
            }
        }
    }

    private static boolean lambda(Method m) {
        return m.name().startsWith("lambda$");
    }

    private void add(EventRequestManager erm, Location l, String step) {
        BreakpointRequest bp = erm.createBreakpointRequest(l);
        bp.setSuspendPolicy(EventRequest.SUSPEND_EVENT_THREAD);
        bp.putProperty("step", step);
        bp.enable();
        breakpoints.add(bp);
    }

    private void events(VirtualMachine vm) {
        EventRequestManager erm = vm.eventRequestManager();
        try {
            while (true) {
                EventSet set = vm.eventQueue().remove();
                boolean hold = false;
                for (Event ev : set) {
                    if (ev instanceof ClassPrepareEvent cp) {
                        arm(erm, cp.referenceType());
                    } else if (ev instanceof BreakpointEvent bp) {
                        String name = bp.thread().name();
                        if (workers.contains(name) && !free) {
                            synchronized (this) {
                                parked.put(name, (String) bp.request().getProperty("step"));
                                refs.put(name, bp.thread());
                                notifyAll();
                            }
                            hold = true;
                        }
                    } else if (ev instanceof ThreadDeathEvent d) {
                        String name = d.thread().name();
                        if (workers.contains(name)) {
                            synchronized (this) {
                                ended.add(name);
                                notifyAll();
                            }
                        }
                    } else if (ev instanceof VMDeathEvent || ev instanceof VMDisconnectEvent) {
                        synchronized (this) {
                            gone = true;
                            notifyAll();
                        }
                        return;
                    }
                }
                if (!hold) {
                    set.resume();
                }
            }
        } catch (InterruptedException | com.sun.jdi.VMDisconnectedException e) {
            synchronized (this) {
                gone = true;
                notifyAll();
            }
        }
    }

    private void follow(List<String> threads, List<String[]> schedule, double timeout) throws ScheduleError,
            InterruptedException {
        long startup = (long) (timeout * 1000) + 30_000;          // class loading in a debugged JVM
        for (String t : threads) {
            awaitParked(t, startup, "did not reach the gate");
        }
        for (String t : threads) {
            release(t, timeout, "did not reach its first step");
        }
        int i = 0;
        for (String[] s : schedule) {
            i++;
            String t = s[0];
            String step = s[1];
            String at;
            synchronized (this) {
                if (!workers.contains(t)) {
                    throw new ScheduleError("step " + i + " names thread " + t + ", which the run does not have");
                }
                if (ended.contains(t) && !parked.containsKey(t)) {
                    throw new ScheduleError("step " + i + " (" + t + " " + step + "): " + t + " has ended");
                }
                at = parked.get(t);
            }
            if (!step.equals(at)) {
                throw new ScheduleError("step " + i + " (" + t + " " + step + "): " + t + " is parked at " + at
                        + ", not " + step);
            }
            release(t, timeout, "did not park again after step " + i + " (" + step + ")");
        }
    }

    private synchronized void awaitParked(String t, long ms, String what) throws ScheduleError, InterruptedException {
        long end = System.currentTimeMillis() + ms;
        while (!parked.containsKey(t) && !ended.contains(t) && !gone) {
            long left = end - System.currentTimeMillis();
            if (left <= 0) {
                throw new ScheduleError(t + " " + what + " within " + ms / 1000.0 + "s");
            }
            wait(left);
        }
        if (!parked.containsKey(t)) {
            throw new ScheduleError(t + " " + what + ": it ended");
        }
    }

    /** Resume a parked worker and wait until it parks at its next point or ends. */
    private void release(String t, double timeout, String what) throws ScheduleError, InterruptedException {
        ThreadReference ref;
        synchronized (this) {
            parked.remove(t);
            ref = refs.get(t);
        }
        ref.resume();
        long end = System.currentTimeMillis() + (long) (timeout * 1000);
        synchronized (this) {
            while (!parked.containsKey(t) && !ended.contains(t) && !gone) {
                long left = end - System.currentTimeMillis();
                if (left <= 0) {
                    throw new ScheduleError(t + " " + what + " within " + timeout + "s: " + where(ref));
                }
                wait(left);
            }
            System.out.println("DXPARK " + t + " " + parked.getOrDefault(t, gone ? "<gone>" : "<end>"));
        }
    }

    private static String where(ThreadReference ref) {
        String status = switch (ref.status()) {
            case ThreadReference.THREAD_STATUS_MONITOR -> "blocked on a monitor";
            case ThreadReference.THREAD_STATUS_WAIT -> "waiting";
            case ThreadReference.THREAD_STATUS_SLEEPING -> "sleeping";
            case ThreadReference.THREAD_STATUS_RUNNING -> "running";
            default -> "status " + ref.status();
        };
        try {
            ref.suspend();
            StackFrame f = ref.frame(0);
            Location l = f.location();
            return status + " in " + l.declaringType().name() + "." + l.method().name() + " line " + l.lineNumber();
        } catch (Exception e) {
            return status;
        }
    }

    /** After the schedule: clear the breakpoints and let every worker run to its end. */
    private void finish() {
        free = true;
        for (BreakpointRequest bp : breakpoints) {
            try {
                bp.disable();
            } catch (VMDisconnectedException alreadyGone) {
                break;      // the target exited first (JDK 17 races here): nothing left to clean
            }
        }
        List<ThreadReference> held;
        synchronized (this) {
            held = new ArrayList<>();
            for (String t : parked.keySet()) {
                held.add(refs.get(t));
            }
            parked.clear();
        }
        for (ThreadReference r : held) {
            try {
                r.resume();
            } catch (VMDisconnectedException alreadyGone) {
                break;
            }
        }
    }

    private synchronized void awaitGone(long ms) throws InterruptedException {
        long end = System.currentTimeMillis() + ms;
        while (!gone) {
            long left = end - System.currentTimeMillis();
            if (left <= 0) {
                return;
            }
            wait(left);
        }
    }
}
