-- complain if script is sourced in psql, rather than via CREATE EXTENSION
\echo Use "ALTER EXTENSION vector UPDATE TO '0.9.0'" to load this file. \quit

-- Internal C functions for getting index statistics
CREATE FUNCTION pg_vector_hnsw_stats_internal(regclass)
	RETURNS record
	AS 'MODULE_PATHNAME' LANGUAGE C STABLE STRICT PARALLEL SAFE;

CREATE FUNCTION pg_vector_ivfflat_stats_internal(regclass)
	RETURNS record
	AS 'MODULE_PATHNAME' LANGUAGE C STABLE STRICT PARALLEL SAFE;

-- View for HNSW index statistics
CREATE VIEW pg_vector_hnsw_stats AS
SELECT
    c.oid::regclass AS index_name,
    pg_relation_size(c.oid) AS index_size_bytes,
    (stats.info).f1 AS m,
    (stats.info).f2 AS ef_construction,
    (stats.info).f3 AS num_pages,
    (stats.info).f4 AS index_size,
    (stats.info).f5 AS dimensions
FROM
    pg_class c
    JOIN pg_index i ON c.oid = i.indexrelid
    JOIN pg_am am ON c.relam = am.oid
    CROSS JOIN LATERAL (
        SELECT pg_vector_hnsw_stats_internal(c.oid) AS info
    ) AS stats(info)
WHERE
    am.amname = 'hnsw'
    AND c.relkind = 'i';

-- View for IVFFlat index statistics
CREATE VIEW pg_vector_ivfflat_stats AS
SELECT
    c.oid::regclass AS index_name,
    pg_relation_size(c.oid) AS index_size_bytes,
    (stats.info).f1 AS lists,
    (stats.info).f2 AS num_pages,
    (stats.info).f3 AS index_size,
    (stats.info).f4 AS dimensions
FROM
    pg_class c
    JOIN pg_index i ON c.oid = i.indexrelid
    JOIN pg_am am ON c.relam = am.oid
    CROSS JOIN LATERAL (
        SELECT pg_vector_ivfflat_stats_internal(c.oid) AS info
    ) AS stats(info)
WHERE
    am.amname = 'ivfflat'
    AND c.relkind = 'i';

-- Function to get basic index health information
CREATE FUNCTION pg_vector_index_health(index_name regclass)
RETURNS TABLE (
    index_type text,
    index_size_mb numeric,
    health_score integer,
    recommendations text[]
)
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    am_name text;
    idx_size bigint;
    health integer := 100;
    recs text[] := ARRAY[]::text[];
BEGIN
    -- Get index access method
    SELECT a.amname, pg_relation_size(index_name)
    INTO am_name, idx_size
    FROM pg_class c
    JOIN pg_am a ON c.relam = a.oid
    WHERE c.oid = index_name;

    IF am_name IS NULL THEN
        RAISE EXCEPTION 'Index % not found or is not a valid index', index_name;
    END IF;

    IF am_name NOT IN ('hnsw', 'ivfflat') THEN
        RAISE EXCEPTION 'Index % is not an HNSW or IVFFlat index', index_name;
    END IF;

    -- Basic health checks
    IF idx_size = 0 THEN
        health := 0;
        recs := array_append(recs, 'Index is empty - no vectors indexed');
    ELSIF idx_size < 1024 * 1024 THEN
        recs := array_append(recs, 'Index is very small - consider increasing data size for better performance');
        health := health - 10;
    END IF;

    RETURN QUERY SELECT
        am_name,
        ROUND((idx_size::numeric / (1024 * 1024))::numeric, 2),
        health,
        recs;
END;
$$;

COMMENT ON VIEW pg_vector_hnsw_stats IS 'Statistics for HNSW vector indexes';
COMMENT ON VIEW pg_vector_ivfflat_stats IS 'Statistics for IVFFlat vector indexes';
COMMENT ON FUNCTION pg_vector_index_health(regclass) IS 'Health check and recommendations for vector indexes';
