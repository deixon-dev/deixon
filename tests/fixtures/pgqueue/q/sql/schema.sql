CREATE TYPE q_job_status AS ENUM ('todo', 'doing', 'done');

CREATE TABLE q_jobs (
    id bigserial PRIMARY KEY,
    queueing_lock text,
    status q_job_status DEFAULT 'todo' NOT NULL
);

CREATE TABLE q_events (
    id bigserial PRIMARY KEY,
    job_id bigint NOT NULL REFERENCES q_jobs ON DELETE CASCADE
);

CREATE TABLE q_schedules (
    id bigserial PRIMARY KEY,
    job_id bigint REFERENCES q_jobs(id) NULL,
    CONSTRAINT q_schedules_unique UNIQUE (job_id)
);

-- at most one waiting job per queueing lock
CREATE UNIQUE INDEX q_jobs_queueing_lock_idx ON q_jobs (queueing_lock) WHERE status = 'todo';

CREATE FUNCTION q_unlink_schedules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE q_schedules SET job_id = NULL WHERE job_id = OLD.id;
    RETURN OLD;
END;
$$;

CREATE TRIGGER q_unlink_schedules_on_delete BEFORE DELETE ON q_jobs
    FOR EACH ROW EXECUTE PROCEDURE q_unlink_schedules();
