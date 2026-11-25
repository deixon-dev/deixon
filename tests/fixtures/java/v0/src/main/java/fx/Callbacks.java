package fx;

import java.util.function.Consumer;
import org.apache.zookeeper.AsyncCallback;
import org.apache.zookeeper.WatchedEvent;
import org.apache.zookeeper.Watcher;
import org.example.events.ChangeListener;

/** Fixture: callbacks a library runs on its own thread. The ZooKeeper types are not on the solver's path; they
 *  are named through the imports, as in a real project without its jars. */
public class Callbacks {
    /** good: a named Watcher's process runs on ZooKeeper's event thread: a pair with the caller */
    public static class Named implements Watcher {
        private int x;

        public void process(WatchedEvent e) {
            x = 1;
        }

        public int get() {
            return x;
        }
    }

    /** good: an anonymous AsyncCallback the same way */
    public static class Anon {
        private int x;

        public Object register() {
            return new AsyncCallback.StringCallback() {
                public void processResult(int rc, String path, Object ctx, String name) {
                    x = 2;
                }
            };
        }

        public int get() {
            return x;
        }
    }

    /** good: a lambda passed where a project method takes a Watcher */
    public static class ViaLambda {
        private int x;

        public void watch(Watcher w) {
        }

        public void register() {
            watch(e -> x = 3);
        }

        public int get() {
            return x;
        }
    }

    /** bad look-alike: a lambda passed as a Consumer runs synchronously: no context, no pair */
    public static class Sync {
        private int x;

        public void each(Consumer<Integer> f) {
            f.accept(1);
        }

        public void go() {
            each(v -> x = v);
        }

        public int get() {
            return x;
        }
    }

    /** bad look-alike: two watchers of one library package run on its one event thread: no pair between them */
    public static class Two {
        static int x;
    }

    public static class TwoA implements Watcher {
        public void process(WatchedEvent e) {
            Two.x = Two.x + 1;
        }
    }

    public static class TwoB implements Watcher {
        public void process(WatchedEvent e) {
            Two.x = Two.x + 2;
        }
    }

    /** good, by name (confidence structure+name): a library interface named ...Listener is a callback type */
    public static class OnChange implements ChangeListener {
        private int x;

        public void changed(Object event) {
            x = 4;
        }

        public int get() {
            return x;
        }
    }
}
