export function runSync(job) {
  let ready = true;
  setTimeout(() => {
    if (ready) {
      job.go();
    }
  }, 50);
  ready = job.ok;
}
export async function runEarly(job) {
  let armed = true;
  await job.boot();
  setTimeout(() => {
    if (armed) {
      job.go();
    }
  }, 50);
  armed = job.ok;
}
export async function runAwaited(job) {
  let flag = true;
  await job.boot();
  setTimeout(async () => {
    await job.poll();
    if (flag) {
      job.go();
    }
  }, 50);
  flag = job.ok;
}
