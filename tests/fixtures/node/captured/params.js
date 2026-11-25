export async function rotate(item) {
  setTimeout(() => {
    commit(item);
  }, 50);
  await settle(item);
  item = refresh(item);
}
