package compat;

import java.util.List;

/**
 * Deprecated compatibility bridge, kept only for the legacy profile.
 *
 * Compiled only under {@code -Plegacy} (see pom.xml): the default build does
 * not add {@code src/legacy/java}, so this path is not reachable from a
 * supported configuration.
 */
@Deprecated
public class LegacyBridge {
    private List<String> appenders;

    public void callAppenders() {
        List<String> aai;
        synchronized (this) {
            aai = this.appenders;
        }
        if (aai != null) {
            for (String a : aai) {
                emit(a);
            }
        }
    }

    public void removeAllAppenders() {
        this.appenders = null;   // unguarded write of the field read under the lock
    }

    private void emit(String a) {
    }
}
