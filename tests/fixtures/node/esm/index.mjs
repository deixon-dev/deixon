import { mul } from "./ops.mjs";
import fs from "node:fs";

const seen = new Map();

export function record(k, v) {
  seen.set(k, mul(v, 2));
}

export function lookup(k) {
  return seen.get(k);
}

export function dump(path) {
  fs.writeFileSync(path, JSON.stringify([...seen]));
}

export default function clear() {
  seen.clear();
}
