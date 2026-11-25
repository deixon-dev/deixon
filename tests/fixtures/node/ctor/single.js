export const stats = {
  count: 0,
  async bump() {
    await tick();
    this.count += 1;
  },
  read() {
    return this.count;
  }
};
export async function reset() {
  await tick();
  stats.count = 0;
}
