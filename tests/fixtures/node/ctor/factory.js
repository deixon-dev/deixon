export function createCounter() {
  const counter = {
    n: 0,
    async inc() {
      await tick();
      this.n += 1;
    },
    async dec() {
      await tick();
      this.n -= 1;
    }
  };
  return counter;
}
