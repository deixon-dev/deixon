export {val} from "./dep2.mjs";
export * from "./dep3.mjs";
export * as ns3 from "./dep3.mjs";
export {default as dflt} from "./dep2.mjs";
const seen = typeof val;  // unbound here: re-exports bind nothing locally
console.log(seen);
