import { parentPort } from "node:worker_threads";

export function ready(m: unknown) { parentPort!.postMessage(m); }
export function onMsg(cb: (m: unknown) => void) { parentPort!.on("message", cb); }
export function cast(m: unknown) { (parentPort as object as { postMessage(x: unknown): void }).postMessage(m); }
