-- SINGLE COLUMN B-TREE INDEXING
SELECT
    l_orderkey AS order_id,
    COUNT(*) AS line_item_count,
    SUM(l_quantity) AS total_units,
    ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS total_after_discount
FROM public.lineitem
GROUP BY l_orderkey
ORDER BY l_orderkey;

-- Create Btree index on lineitem
CREATE INDEX test_lineitem_btree
ON public.lineitem USING btree (l_orderkey);

-- With index run this 
SELECT
    l_orderkey AS order_id,
    COUNT(*)  AS line_item_count,
    SUM(l_quantity) AS total_units,
    ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS total_after_discount
FROM public.lineitem
GROUP BY l_orderkey
ORDER BY l_orderkey;

-- To restart drop the index you created 
DROP INDEX public.test_lineitem_btree;






-- MULTIPLE COLUMN B-TREE INDEXING

-- Without additional index: run this first
SELECT
    l_orderkey AS order_id,
    COUNT(*) AS line_item_count,
    SUM(l_quantity) AS total_units,
    ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS total_after_discount
FROM public.lineitem
GROUP BY l_orderkey
ORDER BY l_orderkey;

-- Create multiple-column B-tree index
CREATE INDEX test_lineitem_composite
ON public.lineitem USING btree (
    l_orderkey,
    l_quantity,
    l_extendedprice,
    l_discount
);

-- With index: run the SAME query
SELECT
    l_orderkey AS order_id,
    COUNT(*) AS line_item_count,
    SUM(l_quantity) AS total_units,
    ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS total_after_discount
FROM public.lineitem
GROUP BY l_orderkey
ORDER BY l_orderkey;

-- Record index storage
SELECT pg_size_pretty(
    pg_relation_size('public.test_lineitem_composite')
) AS multiple_column_index_size;

-- To restart: drop the index you created
DROP INDEX IF EXISTS public.test_lineitem_composite;
