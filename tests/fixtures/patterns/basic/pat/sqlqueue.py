"""sql-shared-write: a hand-rolled job lease over raw SQL, spread across functions.

fetch reads the row, reclaim_job and fail_job write it back: two workers that
read before either writes both write from the old value. No ORM in sight, so
only the raw-SQL sharing rule fires here, not db-read-modify-write.
"""

import sqlite3
import threading

DB = sqlite3.connect("jobs.db", check_same_thread=False)


def fetch_job():
    cur = DB.execute("SELECT id, tries FROM jobs WHERE state = 'pending' LIMIT 1")
    return cur.fetchone()


def reclaim_job(job_id):
    DB.execute("UPDATE jobs SET tries = tries + 1, state = 'running' WHERE id = ?", (job_id,))
    DB.commit()


def fail_job(job_id):
    DB.execute("UPDATE jobs SET state = 'failed' WHERE id = ?", (job_id,))
    DB.commit()


def worker():
    while True:
        row = fetch_job()
        if row is None:
            return
        reclaim_job(row[0])
        fail_job(row[0])


threads = [threading.Thread(target=worker) for _ in range(2)]
