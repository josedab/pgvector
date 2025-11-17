-- Test observability features for HNSW and IVFFlat indexes

SET enable_seqscan = off;

-- Create test table with HNSW index
CREATE TABLE hnsw_test (id int, val vector(3));
INSERT INTO hnsw_test (id, val) VALUES
    (1, '[1,2,3]'),
    (2, '[4,5,6]'),
    (3, '[7,8,9]'),
    (4, '[2,3,4]'),
    (5, '[5,6,7]');

CREATE INDEX hnsw_test_idx ON hnsw_test USING hnsw (val vector_l2_ops) WITH (m = 16, ef_construction = 64);

-- Test HNSW stats view
SELECT
    index_name::text,
    m,
    ef_construction,
    dimensions
FROM pg_vector_hnsw_stats
WHERE index_name::text LIKE '%hnsw_test_idx%';

-- Test index health function for HNSW
SELECT
    index_type,
    health_score >= 0 AS has_health_score,
    array_length(recommendations, 1) >= 0 AS has_recommendations
FROM pg_vector_index_health('hnsw_test_idx'::regclass);

DROP TABLE hnsw_test;

-- Create test table with IVFFlat index
CREATE TABLE ivfflat_test (id int, val vector(3));
INSERT INTO ivfflat_test (id, val) VALUES
    (1, '[1,2,3]'),
    (2, '[4,5,6]'),
    (3, '[7,8,9]'),
    (4, '[2,3,4]'),
    (5, '[5,6,7]'),
    (6, '[8,9,10]'),
    (7, '[3,4,5]'),
    (8, '[6,7,8]'),
    (9, '[9,10,11]'),
    (10, '[1,3,5]');

CREATE INDEX ivfflat_test_idx ON ivfflat_test USING ivfflat (val vector_l2_ops) WITH (lists = 3);

-- Test IVFFlat stats view
SELECT
    index_name::text,
    lists,
    dimensions
FROM pg_vector_ivfflat_stats
WHERE index_name::text LIKE '%ivfflat_test_idx%';

-- Test index health function for IVFFlat
SELECT
    index_type,
    health_score >= 0 AS has_health_score,
    array_length(recommendations, 1) >= 0 AS has_recommendations
FROM pg_vector_index_health('ivfflat_test_idx'::regclass);

DROP TABLE ivfflat_test;

-- Test error handling for non-vector indexes
CREATE TABLE regular_table (id int);
CREATE INDEX regular_idx ON regular_table (id);

-- This should raise an error
\set ON_ERROR_STOP off
SELECT * FROM pg_vector_index_health('regular_idx'::regclass);
\set ON_ERROR_STOP on

DROP TABLE regular_table;
