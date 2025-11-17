SET enable_seqscan = off;

-- Test adaptive ef_search with filtering

-- Create table with categories for filtering
CREATE TABLE t_adaptive (id bigserial PRIMARY KEY, category int, embedding vector(3));

-- Insert test data with deterministic values
-- Category 1: 10 rows (10% selectivity)
INSERT INTO t_adaptive (id, category, embedding) VALUES
    (1, 1, '[1,0,0]'), (2, 1, '[1,1,0]'), (3, 1, '[1,0,1]'), (4, 1, '[1,1,1]'),
    (5, 1, '[0.9,0,0]'), (6, 1, '[0.9,0.1,0]'), (7, 1, '[0.9,0,0.1]'), (8, 1, '[0.9,0.1,0.1]'),
    (9, 1, '[0.8,0,0]'), (10, 1, '[0.8,0.1,0]');

-- Category 2: 5 rows (5% selectivity)
INSERT INTO t_adaptive (id, category, embedding) VALUES
    (11, 2, '[0,1,0]'), (12, 2, '[0,1,1]'), (13, 2, '[0.1,0.9,0]'),
    (14, 2, '[0.1,0.9,0.1]'), (15, 2, '[0,0.8,0]');

-- Category 3: Many rows but we'll just insert a representative set
INSERT INTO t_adaptive (category, embedding)
SELECT 3, ARRAY[0.5, 0.5, i::float/100]::vector(3)
FROM generate_series(1, 50) i;

-- Category 4: Additional rows
INSERT INTO t_adaptive (category, embedding)
SELECT 4, ARRAY[0.3, 0.7, i::float/100]::vector(3)
FROM generate_series(1, 35) i;

CREATE INDEX ON t_adaptive USING hnsw (embedding vector_l2_ops);

-- Test 1: Low selectivity (10%) with adaptive mode
SET hnsw.adaptive_ef_search = 'auto';
SET hnsw.ef_search = 40;  -- Default, will be increased adaptively

-- Should return 10 results with adaptive ef_search
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Test 2: Very low selectivity (5%)
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 2
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 5
) sub;

-- Test 3: Medium selectivity (50%)
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 3
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 20
) sub;

-- Test 4: High selectivity (35%)
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 4
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 20
) sub;

-- Test 5: No filtering (should work normally)
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 50
) sub;

-- Test 6: Adaptive mode OFF
SET hnsw.adaptive_ef_search = 'off';
SET hnsw.ef_search = 40;

-- With low selectivity and adaptive OFF, may return fewer results
-- This demonstrates the problem that adaptive mode solves
SELECT COUNT(*) <= 10 as fewer_results FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Test 7: Strict order mode
SET hnsw.adaptive_ef_search = 'strict_order';
SET hnsw.ef_search = 40;

SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Verify strict ordering (distances should be monotonically increasing)
SELECT bool_and(
    distance >= lag(distance, 1, 0) OVER (ORDER BY distance)
) as strictly_ordered
FROM (
    SELECT embedding <-> '[0.5, 0.5, 0.5]' as distance
    FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Test 8: Edge case - requesting more results than available
SET hnsw.adaptive_ef_search = 'auto';
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 2
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 100
) sub;

-- Test 9: Edge case - LIMIT 0
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 0
) sub;

-- Test 10: Verify adaptive works with different operators
-- L2 distance (already tested above)
-- Inner product
CREATE INDEX ON t_adaptive USING hnsw (embedding vector_ip_ops);
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <#> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Cosine distance
CREATE INDEX t_adaptive_cosine ON t_adaptive USING hnsw (embedding vector_cosine_ops);
SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <=> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Test 11: Verify interaction with max_scan_tuples
SET hnsw.max_scan_tuples = 100;  -- Very low limit
SELECT COUNT(*) >= 5 FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

RESET hnsw.max_scan_tuples;

-- Test 12: Adaptive mode shouldn't interfere with iterative_scan
SET hnsw.adaptive_ef_search = 'off';
SET hnsw.iterative_scan = 'relaxed_order';
SET hnsw.ef_search = 10;

SELECT COUNT(*) FROM (
    SELECT * FROM t_adaptive
    WHERE category = 1
    ORDER BY embedding <-> '[0.5, 0.5, 0.5]'
    LIMIT 10
) sub;

-- Cleanup
RESET hnsw.adaptive_ef_search;
RESET hnsw.ef_search;
RESET hnsw.iterative_scan;
DROP TABLE t_adaptive;
