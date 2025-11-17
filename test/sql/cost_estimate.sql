-- Test cost estimation improvements for HNSW and IVFFlat indexes
-- This test verifies that the enhanced cost model correctly estimates
-- query costs under various conditions

-- Setup: Create test table with sufficient rows for meaningful cost estimates
CREATE TABLE cost_test_items (
    id serial PRIMARY KEY,
    embedding vector(3),
    category_id int,
    price numeric
);

-- Insert test data (1000 rows)
INSERT INTO cost_test_items (embedding, category_id, price)
SELECT
    ARRAY[random(), random(), random()]::vector(3),
    (random() * 10)::int,
    (random() * 100)::numeric
FROM generate_series(1, 1000);

-- Create HNSW index
CREATE INDEX idx_hnsw_embedding ON cost_test_items USING hnsw (embedding vector_l2_ops);

-- Create IVFFlat index
CREATE INDEX idx_ivfflat_embedding ON cost_test_items USING ivfflat (embedding vector_l2_ops) WITH (lists = 20);

-- Analyze to update statistics
ANALYZE cost_test_items;

-- Test 1: Basic HNSW query (no filters)
-- Expected: Should use index scan
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 2: HNSW query with selective filter
-- Expected: Cost model should account for filtering selectivity
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
WHERE category_id = 1
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 3: HNSW query with low-selectivity filter
-- Expected: Higher cost estimate due to low filtering selectivity
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
WHERE category_id < 5
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 4: HNSW with different ef_search values
-- Expected: Higher ef_search should increase cost estimate
SET hnsw.ef_search = 10;
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

SET hnsw.ef_search = 100;
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

RESET hnsw.ef_search;

-- Test 5: Basic IVFFlat query
-- Expected: Should use index scan
DROP INDEX idx_hnsw_embedding;  -- Remove HNSW to test IVFFlat
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 6: IVFFlat with different probes values
-- Expected: More probes should increase cost estimate
SET ivfflat.probes = 1;
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

SET ivfflat.probes = 5;
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

RESET ivfflat.probes;

-- Test 7: IVFFlat with filtering
-- Expected: Cost model should account for filtering
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
WHERE price > 50
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 8: Compare seq scan vs index scan costs
-- With enable_seqscan on, planner should choose based on accurate costs
SET enable_seqscan = on;

EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 10;

-- Test 9: Large LIMIT - might prefer seq scan
EXPLAIN (COSTS ON)
SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 500;

-- Test 10: Debug logging verification
-- Set client_min_messages to DEBUG1 to see cost estimate logging
SET client_min_messages = DEBUG1;

SELECT * FROM cost_test_items
ORDER BY embedding <-> '[0.5,0.5,0.5]'
LIMIT 5;

RESET client_min_messages;

-- Cleanup
DROP TABLE cost_test_items;
