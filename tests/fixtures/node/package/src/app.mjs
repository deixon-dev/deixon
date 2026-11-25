import { hidden } from "../node_modules/dep/index.js";

export function shown() {
  return hidden() + 1;
}
