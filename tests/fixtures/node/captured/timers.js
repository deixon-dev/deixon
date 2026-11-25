export async function scheduleJob(job) {
  let pending = true;
  job.prepare();
  setTimeout(() => {
    if (pending) {
      job.run();
    }
  }, 100);
  await job.drain();
  pending = job.armed;
}
