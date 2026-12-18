-- Size of the Apparition raw schema plus the schema written by
-- dana-sullivan/xdr-analytics (DevBot uses devbot).
-- pg_total_relation_size includes the heap, TOAST, and indexes.
-- Views are included only when they have storage, which they do not.
-- Change the schema names if the xdr-analytics target schema is not devbot.
SELECT
    n.nspname AS schema_name,
    pg_size_pretty(SUM(pg_total_relation_size(c.oid))) AS pretty_size,
    SUM(pg_total_relation_size(c.oid))::bigint AS bytes
FROM pg_class AS c
INNER JOIN pg_namespace AS n
    ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'm', 'p')
    AND (
        n.nspname = 'apparition_raw'
        OR n.nspname = 'devbot'
        OR n.nspname LIKE 'devbot\_%' ESCAPE '\'
    )
GROUP BY n.nspname
ORDER BY n.nspname;

SELECT
    pg_size_pretty(SUM(pg_total_relation_size(c.oid))) AS total_pretty,
    SUM(pg_total_relation_size(c.oid))::bigint AS total_bytes
FROM pg_class AS c
INNER JOIN pg_namespace AS n
    ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'm', 'p')
    AND (
        n.nspname = 'apparition_raw'
        OR n.nspname = 'devbot'
        OR n.nspname LIKE 'devbot\_%' ESCAPE '\'
    );
