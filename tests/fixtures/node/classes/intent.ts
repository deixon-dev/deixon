import * as cluster from "cluster";

// A Lock-typed field (Java's Lock-name heuristic would claim intent) and a
// process start in a method (not "starts a thread"): both must stay silent.
export class Svc {
  private gate: Lock | null = null;

  scale(): void {
    cluster.fork();
  }
}
