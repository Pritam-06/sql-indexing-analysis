-- TESTING NESTED QUERY B-TREE INDEXING
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    c.c_custkey AS customer_id,
    c.c_name AS customer_name,
    c.c_nationkey AS nation_id,
    c.c_acctbal AS account_balance
FROM public.customer AS c
WHERE c.c_custkey IN (
    SELECT o.o_custkey
    FROM public.orders AS o
    WHERE o.o_orderkey IN (
        SELECT l.l_orderkey
        FROM public.lineitem AS l
        WHERE l.l_shipdate >= DATE '1995-01-01'
          AND l.l_shipdate <  DATE '1995-02-01'
    )
)
ORDER BY c.c_custkey;


-- Created a index 
CREATE INDEX idx_nested_shipdate
ON public.lineitem USING btree (l_shipdate);

-- Run the same query again 
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    c.c_custkey AS customer_id,
    c.c_name AS customer_name,
    c.c_nationkey AS nation_id,
    c.c_acctbal AS account_balance
FROM public.customer AS c
WHERE c.c_custkey IN (
    SELECT o.o_custkey
    FROM public.orders AS o
    WHERE o.o_orderkey IN (
        SELECT l.l_orderkey
        FROM public.lineitem AS l
        WHERE l.l_shipdate >= DATE '1995-01-01'
          AND l.l_shipdate <  DATE '1995-02-01'
    )
)
ORDER BY c.c_custkey;


-- Record Storage
SELECT
    pg_relation_size('public.idx_nested_shipdate') AS index_bytes,
    pg_size_pretty(
        pg_relation_size('public.idx_nested_shipdate')
    ) AS index_size;


DROP INDEX IF EXISTS public.idx_nested_shipdate;
