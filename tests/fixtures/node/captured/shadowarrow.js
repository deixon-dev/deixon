export async function check(item) {
  let status = 0;
  const done = fetch(item).then(status => {
    return status > 0;
  });
  await settle(item);
  status = refresh(status);
  return done;
}
