-- File format:
    -- query_name --
    -- description
    -- %s-templated QUERY

-- delete_old_jobs --
-- Delete finished jobs
DELETE FROM q_jobs WHERE status = 'done';

-- get_job_status --
-- One job's status
SELECT status FROM q_jobs WHERE id = %(job_id)s;

-- get_waiting_job_by_lock --
-- The waiting job holding a queueing lock
SELECT id FROM q_jobs WHERE queueing_lock = %(lock)s AND status = 'todo';
