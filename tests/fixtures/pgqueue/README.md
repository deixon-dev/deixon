# pgqueue fixture

A small task-queue package written for the tests, in the shape of a PostgreSQL-backed
task queue: the schema is plain SQL with an enum type, a partial unique
index, a delete trigger and migrations, and the code runs named queries from
`q/sql/queries.sql` through `sql.queries["name"]`.
