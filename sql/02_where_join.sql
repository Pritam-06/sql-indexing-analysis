--SINGLE COLUMN
SELECT
    o.o_orderkey AS order_id,
    o.o_custkey AS customer_id,
    l.l_linenumber AS line_number,
    l.l_shipdate AS ship_date,
    l.l_quantity AS quantity,
    ROUND(l.l_extendedprice * (1 - l.l_discount), 2)
        AS price_after_discount
FROM public.orders AS o
JOIN public.lineitem AS l
    ON l.l_orderkey = o.o_orderkey
WHERE l.l_shipdate >= DATE '1995-01-01'
  AND l.l_shipdate < DATE '1995-02-01';

-- Create single-column B-tree index
CREATE INDEX idx_lineitem_shipdate
ON public.lineitem USING btree (l_shipdate);

-- With index: run the SAME query
SELECT
    o.o_orderkey AS order_id,
    o.o_custkey AS customer_id,
    l.l_linenumber AS line_number,
    l.l_shipdate AS ship_date,
    l.l_quantity AS quantity,
    ROUND(l.l_extendedprice * (1 - l.l_discount), 2)
        AS price_after_discount
FROM public.orders AS o
JOIN public.lineitem AS l
    ON l.l_orderkey = o.o_orderkey
WHERE l.l_shipdate >= DATE '1995-01-01'
  AND l.l_shipdate < DATE '1995-02-01';

-- Record index storage
SELECT pg_size_pretty(
    pg_relation_size('public.idx_lineitem_shipdate')
) AS single_column_index_size;

-- Drop the test index
DROP INDEX IF EXISTS public.idx_lineitem_shipdate;




-- MULTIPLE COLUMN 
-- Without additional index: run this first
SELECT
    o.o_orderkey AS order_id,
    o.o_custkey AS customer_id,
    l.l_linenumber AS line_number,
    l.l_shipdate AS ship_date,
    l.l_quantity AS quantity,
    ROUND(l.l_extendedprice * (1 - l.l_discount), 2)
        AS price_after_discount
FROM public.orders AS o
JOIN public.lineitem AS l
    ON l.l_orderkey = o.o_orderkey
WHERE l.l_shipdate >= DATE '1995-01-01'
  AND l.l_shipdate < DATE '1995-02-01';

-- Create multiple-column B-tree index
CREATE INDEX idx_lineitem_shipdate_order
ON public.lineitem USING btree (
    l_shipdate,
    l_orderkey
);

-- With index: run the SAME query
SELECT
    o.o_orderkey AS order_id,
    o.o_custkey AS customer_id,
    l.l_linenumber AS line_number,
    l.l_shipdate AS ship_date,
    l.l_quantity AS quantity,
    ROUND(l.l_extendedprice * (1 - l.l_discount), 2)
        AS price_after_discount
FROM public.orders AS o
JOIN public.lineitem AS l
    ON l.l_orderkey = o.o_orderkey
WHERE l.l_shipdate >= DATE '1995-01-01'
  AND l.l_shipdate < DATE '1995-02-01';

-- Record index storage
SELECT pg_size_pretty(
    pg_relation_size('public.idx_lineitem_shipdate_order')
) AS multiple_column_index_size;

-- Drop the test index
DROP INDEX IF EXISTS public.idx_lineitem_shipdate_order;
