export function tshape(x: number): string {
  if (x > 0) {
    return "pos";
  }
  const tag = x > 1
    ? "big"
    : "small";
  return tag;
}
