package fx;

import java.util.Arrays;
import java.util.Iterator;

/** Fixture: fresh objects held in a local, and factories found through a library interface. */
public class Confined {
    /** a project iterator: next() writes its own field */
    public static class Itr implements Iterator<Integer> {
        private int x;

        public boolean hasNext() {
            return x < 10;
        }

        public Integer next() {
            x = x + 1;
            return x;
        }
    }

    /** a project iterable whose iterator() returns a new Itr each time */
    public static class Deque implements Iterable<Integer> {
        public Itr iterator() {
            return new Itr();
        }
    }

    /** good: a thread and the caller each iterate through a local iterator: no cross-context pair on Itr.x */
    public static class Locals {
        private final Deque deque = new Deque();

        public void start() {
            new Thread(this::drain).start();
        }

        private void drain() {
            Itr it = deque.iterator();
            while (it.hasNext()) {
                it.next();
            }
        }

        public void scan() {
            Itr mine = deque.iterator();
            mine.next();
        }
    }

    /** good: a field stored from iterator() through a library interface (Iterable), whose only project
     *  implementation returns new: the field is owned, so the caller's direct use is a sharing question */
    public static class Held {
        private Iterator<Integer> it;

        public Held(Iterable<Integer> source) {
            this.it = source.iterator();
        }

        public void start() {
            new Thread(() -> it.next()).start();
        }
    }

    /** bad: a local iterator handed to another method escapes: the pair stays */
    public static class Escapes {
        private final Deque deque = new Deque();

        public void start() {
            new Thread(() -> {
                Itr it = deque.iterator();
                consume(it);
                it.next();
            }).start();
        }

        private void consume(Itr i) {
            i.hasNext();
        }

        public void poke(Itr shared) {
            shared.next();
        }
    }

    /** bad: a local assigned from a parameter is not fresh: the pair stays */
    public static class FromParam {
        public void start(Itr given) {
            new Thread(() -> {
                Itr it = given;
                it.next();
            }).start();
        }
    }

    /** a library-interface factory whose project implementation returns an existing object, not a new one */
    public static class Cache implements java.util.function.Supplier<Itr> {
        private final Itr cached = new Itr();

        public Itr get() {
            return cached;
        }
    }

    /** bad: the field comes from Supplier.get(), whose project implementation is not fresh: not owned */
    public static class HeldShared {
        private Itr it;

        public HeldShared(java.util.function.Supplier<Itr> supplier) {
            this.it = supplier.get();
        }

        public void start() {
            new Thread(() -> it.next()).start();
        }
    }

    /** good: a thread iterating a library iterator (a HashMap's entries) does not reach the project's Itr */
    public static class LibraryIter {
        private final java.util.Map<String, Integer> map = new java.util.HashMap<>();

        public void start() {
            new Thread(() -> {
                Iterator<java.util.Map.Entry<String, Integer>> it = map.entrySet().iterator();
                while (it.hasNext()) {
                    it.next();
                }
            }).start();
        }
    }

    /** bad: a thread iterating an Iterator parameter (origin unknown) still reaches the project's Itr */
    public static class ParamIter {
        public void start(Iterator<Integer> given) {
            new Thread(() -> {
                Iterator<Integer> it = given;
                it.next();
            }).start();
        }
    }

    /** bad: a local from a parameter on one path and a library iterator on another: not library-made */
    public static class MixedIter {
        private final java.util.List<Integer> list = new java.util.ArrayList<>();
        private boolean flag;

        public void start(Iterator<Integer> given) {
            new Thread(() -> {
                Iterator<Integer> it = given;
                if (flag) {
                    it = list.iterator();
                }
                it.next();
            }).start();
        }
    }

    /** bad: an element a library method returns (WeakReference.get) may be a project object: its run() is reached */
    public static class Weak {
        private final java.lang.ref.WeakReference<Runnable> ref;

        public Weak(Runnable r) {
            this.ref = new java.lang.ref.WeakReference<>(r);
        }

        public void start() {
            new Thread(() -> {
                Runnable task = ref.get();
                task.run();
            }).start();
        }
    }

    public static class Job2 implements Runnable {
        private int y;

        public void run() {
            y = y + 1;
        }

        public int get() {
            return y;
        }
    }

    // a library view through a local holding a library object
    public static class LocalLibraryIter {
        public void start() {
            new Thread(() -> {
                java.util.Map<String, Integer> m = new java.util.HashMap<>();
                Iterator<java.util.Map.Entry<String, Integer>> it = m.entrySet().iterator();
                while (it.hasNext()) {
                    it.next();
                }
            }).start();
        }
    }

    public static class TwiceAssignedIter {
        public void start(java.util.Map<String, Integer> given) {
            new Thread(() -> {
                java.util.Map<String, Integer> m = new java.util.HashMap<>();
                if (given != null) {
                    m = given;
                }
                Iterator<java.util.Map.Entry<String, Integer>> it = m.entrySet().iterator();
                it.next();
            }).start();
        }
    }

    public static class ParamMapIter {
        public void start(java.util.Map<String, Integer> m) {
            new Thread(() -> run(m)).start();
        }

        private void run(java.util.Map<String, Integer> m) {
            Iterator<java.util.Map.Entry<String, Integer>> it = m.entrySet().iterator();
            it.next();
        }
    }

    // a parameter m used here, and an anonymous class inside that declares its own m: the parameter is not that local
    public static class ParamShadowIter {
        public void start(java.util.Map<String, Integer> m) {
            new Thread(() -> run(m)).start();
        }

        private void run(java.util.Map<String, Integer> m) {
            Runnable r = new Runnable() {
                public void run() {
                    java.util.Map<String, Integer> m = new java.util.HashMap<>();
                    m.size();
                }
            };
            Iterator<java.util.Map.Entry<String, Integer>> it = m.entrySet().iterator();
            it.next();
        }
    }

    // a library view on a generic local the solver cannot type; the JDK's return types, by reflection
    public static class Box<T> {
        T v;
    }

    public static class Gen<T> {
        public void start() {
            new Thread(() -> {
                // a type argument from a library not on the path: the solver cannot type m.entrySet()
                java.util.TreeMap<Box<T>, org.absent.Missing> m = new java.util.TreeMap<>();
                Iterator<java.util.Map.Entry<Box<T>, org.absent.Missing>> it = m.entrySet().iterator();
                it.next();
            }).start();
        }

        /** overloads of Arrays.stream disagree (Stream, IntStream, ...): no type for the chain */
        public Object first(org.absent.Missing[] arr) {
            return Arrays.stream(arr).iterator();
        }

        public void startWith(java.util.Map<Box<T>, String> m) {
            new Thread(() -> {
                Iterator<java.util.Map.Entry<Box<T>, String>> it = m.entrySet().iterator();
                it.next();
            }).start();
        }
    }
}
