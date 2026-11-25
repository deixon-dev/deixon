export async function process(item) {
  let token = acquire(item);
  const done = fetch(item).then(result => {
    return commit(token, result);
  });
  await settle(item);
  token = refresh(token);
  return done;
}
