-- Test HNSW neighbor selection heuristics
SET enable_seqscan = off;

-- Test simple neighbor selection (default)
CREATE TABLE t_simple (val vector(3));
INSERT INTO t_simple (val) VALUES ('[0,0,0]'), ('[1,2,3]'), ('[1,1,1]'), ('[2,2,2]'), ('[3,3,3]');

-- Build index with simple heuristic (default)
SET hnsw.neighbor_selection = 'simple';
CREATE INDEX ON t_simple USING hnsw (val vector_l2_ops) WITH (m = 4, ef_construction = 16);

-- Query should work normally
SELECT * FROM t_simple ORDER BY val <-> '[3,3,3]' LIMIT 3;

-- Insert should use simple heuristic
INSERT INTO t_simple (val) VALUES ('[4,4,4]');
SELECT * FROM t_simple ORDER BY val <-> '[4,4,4]' LIMIT 3;

DROP TABLE t_simple;

-- Test sophisticated neighbor selection
CREATE TABLE t_sophisticated (val vector(3));
INSERT INTO t_sophisticated (val) VALUES ('[0,0,0]'), ('[1,2,3]'), ('[1,1,1]'), ('[2,2,2]'), ('[3,3,3]');

-- Build index with sophisticated heuristic
SET hnsw.neighbor_selection = 'sophisticated';
CREATE INDEX ON t_sophisticated USING hnsw (val vector_l2_ops) WITH (m = 4, ef_construction = 16);

-- Query should work normally
SELECT * FROM t_sophisticated ORDER BY val <-> '[3,3,3]' LIMIT 3;

-- Insert should use sophisticated heuristic from metadata
INSERT INTO t_sophisticated (val) VALUES ('[4,4,4]');
SELECT * FROM t_sophisticated ORDER BY val <-> '[4,4,4]' LIMIT 3;

DROP TABLE t_sophisticated;

-- Test that changing GUC after index creation doesn't affect existing index
CREATE TABLE t_metadata (val vector(3));
INSERT INTO t_metadata (val) VALUES ('[0,0,0]'), ('[1,2,3]'), ('[1,1,1]');

-- Create index with sophisticated
SET hnsw.neighbor_selection = 'sophisticated';
CREATE INDEX ON t_metadata USING hnsw (val vector_l2_ops) WITH (m = 4, ef_construction = 16);

-- Change GUC to simple
SET hnsw.neighbor_selection = 'simple';

-- Insert should still use sophisticated from metadata
INSERT INTO t_metadata (val) VALUES ('[2,2,2]');
SELECT * FROM t_metadata ORDER BY val <-> '[2,2,2]' LIMIT 3;

DROP TABLE t_metadata;

-- Test with high-dimensional vectors
CREATE TABLE t_highdim (val vector(128));

-- Generate some random high-dimensional vectors for testing
INSERT INTO t_highdim (val)
SELECT array_agg(random())::vector(128)
FROM generate_series(1, 100), generate_series(1, 128);

-- Build with sophisticated for high dimensions
SET hnsw.neighbor_selection = 'sophisticated';
CREATE INDEX ON t_highdim USING hnsw (val vector_l2_ops) WITH (m = 16, ef_construction = 64);

-- Query should work
SELECT COUNT(*) FROM t_highdim ORDER BY val <-> array_agg(random())::vector(128) FROM generate_series(1, 128) LIMIT 10;

DROP TABLE t_highdim;

-- Reset to default
SET hnsw.neighbor_selection = 'simple';
