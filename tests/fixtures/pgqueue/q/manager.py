from q import sql


class Manager:
    def __init__(self, connector):
        self.connector = connector

    def delete_old_jobs(self):
        return self.connector.execute_query(query=sql.queries["delete_old_jobs"])

    def get_job_status(self, job_id):
        return self.connector.execute_query_one(query=sql.queries["get_job_status"], job_id=job_id)

    def get_waiting_job_by_lock(self, lock):
        return self.connector.execute_query_one(query=sql.queries["get_waiting_job_by_lock"], lock=lock)
