package t4;

/** The plan generation in effect. Plans must only move forward. */
class Dns {
    int applied;

    void apply(int generation) {
        if (generation > applied) {
            applied = generation;
        }
    }
}
