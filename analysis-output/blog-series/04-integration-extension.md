# Blog 4: Integration, Extension Points, and Usage Patterns

*Part 4 of the pgvector Deep Dive Series*

---

## Introduction

In the previous posts, we explored pgvector's architecture, core algorithms (HNSW and IVFFlat), and design patterns. Now we'll examine how pgvector integrates with PostgreSQL's extension system and explore real-world usage patterns that leverage this integration.

**What you'll learn:**
- How pgvector extends PostgreSQL through the extension API
- Type system integration for custom vector types
- Index Access Method (AM) API implementation
- WAL integration for crash recovery
- Production usage patterns and best practices

**Prerequisites:** Familiarity with PostgreSQL internals and C programming. Read Blog 1 (Architecture) and Blog 3 (Patterns) first.

---

## PostgreSQL Extension Architecture

pgvector is a **PostgreSQL extension**—a dynamically loadable module that extends core database functionality without modifying PostgreSQL source code.

### Extension Initialization

When you run `CREATE EXTENSION vector`, PostgreSQL executes:

1. **Load shared library** (`vector.so` / `vector.dll`)
2. **Execute SQL script** (`vector--0.8.1.sql`)
3. **Call initialization function** (`_PG_init()`)

**From [`src/vector.c:1140`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L1140):**

```c
void _PG_init(void)
{
    // Define GUCs (configuration parameters)
    DefineCustomIntVariable("hnsw.ef_search",
                            "Sets the HNSW ef_search parameter",
                            NULL,
                            &hnsw_ef_search,
                            40,  // Default value
                            1, 1000,  // Min, max
                            PGC_USERSET,
                            0, NULL, NULL, NULL);

    DefineCustomIntVariable("ivfflat.probes",
                            "Sets the IVFFlat probes parameter",
                            NULL,
                            &ivfflat_probes,
                            1,   // Default
                            1, 1000,
                            PGC_USERSET,
                            0, NULL, NULL, NULL);

    // Register additional GUCs for both index types
    DefineCustomIntVariable("hnsw.max_scan_tuples", ...);
    // ... more configuration
}
```

**Key points:**
- **GUCs (Grand Unified Configuration):** PostgreSQL's configuration system
- **PGC_USERSET:** Users can change these per-session (`SET hnsw.ef_search = 100`)
- **Dynamic configuration:** No server restart required

---

## Type System Integration

pgvector defines **four custom vector types** using PostgreSQL's type extension mechanism.

### Type Definition Anatomy

**From [`sql/vector--0.8.1.sql:3`](https://github.com/pgvector/pgvector/blob/a126c02/sql/vector--0.8.1.sql#L3):**

```sql
CREATE TYPE vector;

CREATE FUNCTION vector_in(cstring, oid, integer) RETURNS vector
    IMMUTABLE STRICT PARALLEL SAFE LANGUAGE C AS 'MODULE_PATHNAME';

CREATE FUNCTION vector_out(vector) RETURNS cstring
    IMMUTABLE STRICT PARALLEL SAFE LANGUAGE C AS 'MODULE_PATHNAME';

CREATE FUNCTION vector_typmod_in(cstring[]) RETURNS integer
    IMMUTABLE STRICT PARALLEL SAFE LANGUAGE C AS 'MODULE_PATHNAME';

CREATE TYPE vector (
    INPUT     = vector_in,
    OUTPUT    = vector_out,
    TYPMOD_IN = vector_typmod_in,
    STORAGE   = extended,
    ALIGNMENT = double
);
```

**Components explained:**
- **`vector_in`**: Parses text → binary (e.g., `'[1,2,3]'` → internal representation)
- **`vector_out`**: Formats binary → text (for `SELECT` output)
- **`vector_typmod_in`**: Parses type modifier (e.g., `vector(384)` → dimension check)
- **`STORAGE = extended`**: Use TOAST for large vectors (>2KB automatically compressed)
- **`ALIGNMENT = double`**: Align on 8-byte boundaries (SIMD optimization)

### Input/Output Functions

**Input parser** ([`src/vector.c:193`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L193)):

```c
Datum vector_in(PG_FUNCTION_ARGS)
{
    char *str = PG_GETARG_CSTRING(0);
    int32 typmod = PG_GETARG_INT32(2);  // Dimension from vector(N)

    Vector *result;
    int dim = 0;
    char *lit = str;

    // Parse "[1.0, 2.5, 3.7]"
    if (*lit != '[')
        ereport(ERROR, errmsg("malformed vector literal"));

    lit++;  // Skip '['

    // Count dimensions and parse values
    while (*lit != ']' && *lit != '\0')
    {
        // ... parse float values ...
        dim++;
    }

    // Validate dimension matches type modifier
    if (typmod != -1 && dim != typmod)
        ereport(ERROR,
                errmsg("expected %d dimensions, got %d", typmod, dim));

    // Allocate and populate Vector struct
    result = InitVector(dim);
    // ... copy parsed values ...

    PG_RETURN_POINTER(result);
}
```

**Key features:**
- **Type modifier validation:** `vector(384)` enforces 384 dimensions
- **Error reporting:** `ereport(ERROR, ...)` integrates with PostgreSQL's error system
- **Memory management:** Uses `palloc()` (PostgreSQL memory context)

### The Four Vector Types

| Type | Storage | Use Case | Compression |
|------|---------|----------|-------------|
| `vector` | 32-bit float | General purpose, high precision | 4 bytes/dim |
| `halfvec` | 16-bit float | Memory-constrained, embeddings | 2 bytes/dim |
| `sparsevec` | Sparse format | High-dimensional sparse (e.g., TF-IDF) | 8 bytes/non-zero |
| `bit` | 1-bit | Binary embeddings, Hamming distance | 1 bit/dim |

**Example: halfvec for memory savings**

```sql
-- 1536D OpenAI embeddings: 6KB vs. 3KB per vector
CREATE TABLE embeddings_full (id int, emb vector(1536));   -- 6KB/row
CREATE TABLE embeddings_half (id int, emb halfvec(1536));  -- 3KB/row

-- 1M vectors: 6GB vs. 3GB index size (2× savings)
```

---

## Operator and Function Framework

pgvector defines **distance operators** (`<->`, `<=>`, `<#>`) and **functions** for vector operations.

### Operator Definition

**From [`sql/vector--0.8.1.sql:87`](https://github.com/pgvector/pgvector/blob/a126c02/sql/vector--0.8.1.sql#L87):**

```sql
-- L2 distance operator
CREATE OPERATOR <-> (
    LEFTARG = vector,
    RIGHTARG = vector,
    PROCEDURE = vector_l2_distance,
    COMMUTATOR = '<->'
);

-- Corresponding function
CREATE FUNCTION vector_l2_distance(vector, vector) RETURNS float8
    IMMUTABLE STRICT PARALLEL SAFE LANGUAGE C AS 'MODULE_PATHNAME';
```

**Implementation** ([`src/vector.c:879`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L879)):

```c
Datum vector_l2_distance(PG_FUNCTION_ARGS)
{
    Vector *a = PG_GETARG_VECTOR_P(0);
    Vector *b = PG_GETARG_VECTOR_P(1);

    CheckExpectedDim(a->dim, b->dim);  // Ensure same dimensions

    float distance = 0.0;

    // SIMD-optimized loop (auto-vectorized by compiler)
    for (int i = 0; i < a->dim; i++)
    {
        float diff = a->x[i] - b->x[i];
        distance += diff * diff;
    }

    PG_RETURN_FLOAT8(sqrt(distance));
}
```

**SIMD optimization** (via target clones, see Blog 5):
- Compiler auto-generates SSE4.2, AVX2, AVX-512 versions
- Runtime CPU detection selects fastest implementation
- **2-4× speedup** for distance computations

### Operator Classes

**Operator classes** group operators for index methods.

**From [`sql/vector--0.8.1.sql:210`](https://github.com/pgvector/pgvector/blob/a126c02/sql/vector--0.8.1.sql#L210):**

```sql
CREATE OPERATOR CLASS vector_l2_ops
    DEFAULT FOR TYPE vector USING hnsw AS
    OPERATOR 1 <-> (vector, vector) FOR ORDER BY float_ops,
    FUNCTION 1 vector_l2_distance(vector, vector);

CREATE OPERATOR CLASS vector_cosine_ops
    FOR TYPE vector USING hnsw AS
    OPERATOR 1 <=> (vector, vector) FOR ORDER BY float_ops,
    FUNCTION 1 vector_cosine_distance(vector, vector);
```

**Why operator classes matter:**
- **Index selection:** Planner knows which operators can use HNSW/IVFFlat indexes
- **Distance function binding:** Each opclass maps operator to distance function
- **Flexibility:** Same index method (HNSW) supports multiple distance metrics

**Usage:**

```sql
-- L2 distance (default)
CREATE INDEX ON items USING hnsw (embedding vector_l2_ops);

-- Cosine similarity
CREATE INDEX ON items USING hnsw (embedding vector_cosine_ops);

-- Inner product
CREATE INDEX ON items USING hnsw (embedding vector_ip_ops);
```

---

## Index Access Method (AM) API

pgvector implements PostgreSQL's **Index Access Method API** to create custom index types (HNSW, IVFFlat).

### AM Handler Registration

**From [`src/hnsw.c:598`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnsw.c#L598):**

```c
Datum hnsw_handler(PG_FUNCTION_ARGS)
{
    IndexAmRoutine *amroutine = makeNode(IndexAmRoutine);

    // Index management
    amroutine->ambuild = hnswbuild;           // Build index
    amroutine->aminsert = hnswinsert;         // Insert tuple
    amroutine->ambulkdelete = hnswbulkdelete; // Delete tuples
    amroutine->amvacuumcleanup = hnswvacuumcleanup;

    // Scan interface
    amroutine->ambeginscan = hnswbeginscan;   // Start scan
    amroutine->amrescan = hnswrescan;         // Restart scan
    amroutine->amgettuple = hnswgettuple;     // Get next tuple
    amroutine->amendscan = hnswendscan;       // End scan

    // Cost estimation
    amroutine->amcostestimate = hnswcostestimate;

    // Index properties
    amroutine->amcanorder = false;            // No exact ordering
    amroutine->amcanunique = false;           // No unique constraint
    amroutine->amcanmulticol = false;         // Single column only
    amroutine->amoptionalkey = true;          // Can scan all tuples
    amroutine->amsearcharray = false;         // No array scans
    amroutine->ampredlocks = false;           // No predicate locks
    amroutine->amparallel = false;            // Parallel scan: no

    // Validation
    amroutine->amvalidate = hnswvalidate;
    amroutine->amoptions = hnswoptions;       // Parse WITH (m=16, ...)

    PG_RETURN_POINTER(amroutine);
}
```

**Key callbacks:**

1. **`hnswbuild`**: Bulk index construction
   - Allocates shared memory graph
   - Parallel worker coordination
   - Inserts all vectors into HNSW graph

2. **`hnswinsert`**: Single tuple insertion
   - Called by `INSERT` statements
   - Locks affected graph regions
   - WAL-logged for crash recovery

3. **`hnswgettuple`**: Query scan
   - Implements HNSW search algorithm
   - Returns tuples in approximate distance order
   - Respects `LIMIT` and filtering

4. **`hnswcostestimate`**: Query planning
   - Estimates scan cost for planner
   - Influences index selection
   - Factors: index size, `ef_search`, selectivity

### Build Process

**Parallel index build** ([`src/hnswbuild.c:301`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswbuild.c#L301)):

```c
IndexBuildResult *hnswbuild(Relation heap, Relation index, ...)
{
    HnswBuildState buildstate;

    // 1. Initialize shared memory
    buildstate.graph = HnswInitGraph(index);

    // 2. Scan heap and insert vectors
    reltuples = table_index_build_scan(heap, index, indexInfo,
                                       true,  // Allow parallel
                                       true,  // Progress reporting
                                       BuildCallback,
                                       &buildstate, NULL);

    // 3. Finalize graph structure
    HnswFinalizeGraph(&buildstate);

    // 4. Return statistics
    result = (IndexBuildResult *) palloc(sizeof(IndexBuildResult));
    result->heap_tuples = reltuples;
    result->index_tuples = buildstate.indtuples;

    return result;
}

// Called for each heap tuple by parallel workers
static void BuildCallback(Relation index, ItemPointer tid,
                          Datum *values, bool *isnull, ...)
{
    HnswBuildState *buildstate = (HnswBuildState *) state;

    if (isnull[0])
        return;  // Skip NULL vectors

    Vector *vec = DatumGetVector(values[0]);

    // Insert into HNSW graph (thread-safe)
    HnswInsertElement(buildstate->graph, vec, tid, ...);
}
```

**Parallel build features:**
- **Shared memory graph:** All workers write to same graph
- **Fine-grained locking:** Per-element locks (not whole graph)
- **Progress reporting:** `pg_stat_progress_create_index` integration

---

## WAL Integration for Crash Recovery

pgvector integrates with PostgreSQL's **Write-Ahead Logging (WAL)** to ensure crash recovery and replication support.

### WAL Record Structure

**From [`src/hnswinsert.c:45`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswinsert.c#L45):**

```c
typedef struct HnswInsertWalData
{
    BlockNumber block;          // Graph page modified
    OffsetNumber offnum;        // Element offset
    int level;                  // Element level
    HnswElement element;        // Element data
    // ... neighbor connection data ...
} HnswInsertWalData;

bool hnswinsert(Relation index, Datum *values, bool *isnull, ...)
{
    // ... insert vector into HNSW graph ...

    // Log WAL record
    XLogBeginInsert();
    XLogRegisterData((char *) &waldata, sizeof(HnswInsertWalData));
    XLogRegisterBuffer(0, buffer, REGBUF_STANDARD);
    XLogInsert(RM_HNSW_ID, XLOG_HNSW_INSERT);

    // Mark buffer dirty
    MarkBufferDirty(buffer);

    return true;
}
```

### WAL Replay (Crash Recovery)

**From [`src/hnswxlog.c:78`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswxlog.c#L78):**

```c
void hnsw_redo(XLogReaderState *record)
{
    uint8 info = XLogRecGetInfo(record) & ~XLR_INFO_MASK;

    switch (info)
    {
        case XLOG_HNSW_INSERT:
            // Replay insertion
            HnswRedoInsert(record);
            break;
        case XLOG_HNSW_DELETE:
            // Replay deletion
            HnswRedoDelete(record);
            break;
        // ... other operations ...
    }
}

static void HnswRedoInsert(XLogReaderState *record)
{
    HnswInsertWalData *data = (HnswInsertWalData *) XLogRecGetData(record);
    Buffer buffer = XLogReadBuffer(data->block, ...);

    // Reconstruct insertion: add element + update connections
    HnswReconstructElement(buffer, data->element, data->level, ...);

    MarkBufferDirty(buffer);
    UnlockReleaseBuffer(buffer);
}
```

**Why WAL matters:**
- **Crash recovery:** After crash, PostgreSQL replays WAL to restore consistent state
- **Replication:** Standby servers apply WAL records to mirror primary
- **Point-in-time recovery:** WAL enables PITR backups

**Limitation:** HNSW graph reconstruction from WAL can be slow for large indexes (see RFC-0005 for optimization ideas).

---

## Real-World Usage Patterns

Now let's explore production-proven patterns for using pgvector effectively.

### Pattern 1: Normalized Vectors for Cosine Similarity

**Problem:** Cosine similarity (`<=>`) is slower than L2 distance (`<->`) due to division by magnitude.

**Solution:** Normalize vectors at insertion, use L2 distance (mathematically equivalent for normalized vectors).

```sql
-- Normalization function
CREATE FUNCTION normalize_vector(v vector) RETURNS vector AS $$
    SELECT (v / sqrt((v <#> v))::vector);  -- Divide by magnitude
$$ LANGUAGE SQL IMMUTABLE STRICT;

-- Normalize at insertion
INSERT INTO embeddings (id, vec)
VALUES (1, normalize_vector('[1, 2, 3]'));

-- Use L2 distance (faster) instead of cosine
CREATE INDEX ON embeddings USING hnsw (vec vector_l2_ops);

-- Query with L2 (equivalent to cosine for normalized vectors)
SELECT * FROM embeddings
ORDER BY vec <-> normalize_vector('[4, 5, 6]')
LIMIT 10;
```

**Performance gain:** ~15-20% faster queries (avoid division in hot path).

**When to use:** OpenAI, Cohere, and most modern embeddings are pre-normalized.

### Pattern 2: Half-Precision Indexing

**Problem:** High-dimensional embeddings (1536D) consume excessive memory.

**Solution:** Store full precision, index with half precision.

```sql
-- Table with full precision
CREATE TABLE documents (
    id bigserial PRIMARY KEY,
    content text,
    embedding vector(1536)  -- Full precision storage
);

-- Half-precision indexed column
ALTER TABLE documents ADD COLUMN embedding_half halfvec(1536);

-- Populate half-precision column
UPDATE documents SET embedding_half = embedding::halfvec;

-- Index half-precision (2× memory savings)
CREATE INDEX ON documents USING hnsw (embedding_half halfvec_l2_ops)
WITH (m = 16, ef_construction = 64);

-- Query using half-precision index
SELECT id, content, embedding <-> query_vec AS distance
FROM documents
ORDER BY embedding_half <-> query_vec::halfvec  -- Use indexed column
LIMIT 10;
```

**Trade-offs:**
- **Memory:** 2× reduction (6KB → 3KB per vector)
- **Recall:** ~1-2% loss (acceptable for most applications)
- **Build time:** 30% faster (fewer bytes to process)

### Pattern 3: Hybrid Search (Keyword + Vector)

**Problem:** Pure vector search ignores keyword relevance.

**Solution:** Combine full-text search with vector similarity.

```sql
-- Table with both text and vector columns
CREATE TABLE articles (
    id bigserial PRIMARY KEY,
    title text,
    content text,
    embedding vector(384)
);

-- Indexes for both search types
CREATE INDEX ON articles USING GIN (to_tsvector('english', content));
CREATE INDEX ON articles USING hnsw (embedding vector_l2_ops);

-- Hybrid search: RRF (Reciprocal Rank Fusion)
WITH vector_results AS (
    SELECT id, 1.0 / (row_number() OVER () + 60) AS score
    FROM articles
    ORDER BY embedding <-> $1
    LIMIT 100
),
keyword_results AS (
    SELECT id, 1.0 / (row_number() OVER () + 60) AS score
    FROM articles
    WHERE to_tsvector('english', content) @@ to_tsquery('postgresql')
    ORDER BY ts_rank(...) DESC
    LIMIT 100
)
SELECT
    COALESCE(v.id, k.id) AS id,
    COALESCE(v.score, 0) + COALESCE(k.score, 0) AS combined_score
FROM vector_results v
FULL OUTER JOIN keyword_results k USING (id)
ORDER BY combined_score DESC
LIMIT 20;
```

**When to use:** E-commerce search, document retrieval where both semantic and lexical matches matter.

### Pattern 4: Binary Quantization for Speed

**Problem:** Distance computations dominate query time.

**Solution:** Use 1-bit vectors (`bit` type) for initial filtering, refine with full precision.

```sql
-- Store both binary and full vectors
CREATE TABLE images (
    id bigserial PRIMARY KEY,
    image_path text,
    embedding vector(512),
    embedding_binary bit(512)  -- Binary quantization
);

-- Populate binary vectors (threshold at 0)
UPDATE images SET embedding_binary =
    (SELECT bit_or(
        CASE WHEN embedding[i] > 0 THEN (1::bit)::bit(512) << (511 - i)
             ELSE (0::bit)::bit(512)
        END
    ) FROM generate_series(1, 512) i);

-- Index binary vectors (64× smaller)
CREATE INDEX ON images USING hnsw (embedding_binary bit_hamming_ops);

-- Two-stage search: binary filter + full-precision rerank
WITH candidates AS (
    SELECT id, embedding
    FROM images
    ORDER BY embedding_binary <~> $binary_query  -- Hamming distance
    LIMIT 100  -- Over-fetch
)
SELECT id, embedding <-> $full_query AS distance
FROM candidates
ORDER BY distance
LIMIT 10;
```

**Performance:**
- **Index size:** 64× smaller (512 bytes → 8 bytes per vector)
- **Speed:** 10-20× faster candidate retrieval
- **Accuracy:** 95%+ recall with reranking

**When to use:** Very large datasets (>10M vectors), latency-critical applications.

### Pattern 5: Partitioned Vector Tables

**Problem:** Single table grows too large, index rebuild is slow.

**Solution:** Partition by timestamp or category.

```sql
-- Partitioned table
CREATE TABLE events (
    id bigserial,
    created_at timestamptz NOT NULL,
    event_type text,
    embedding vector(768)
) PARTITION BY RANGE (created_at);

-- Monthly partitions
CREATE TABLE events_2024_11 PARTITION OF events
    FOR VALUES FROM ('2024-11-01') TO ('2024-12-01');

CREATE TABLE events_2024_12 PARTITION OF events
    FOR VALUES FROM ('2024-12-01') TO ('2025-01-01');

-- Index per partition (smaller, faster builds)
CREATE INDEX ON events_2024_11 USING hnsw (embedding vector_l2_ops);
CREATE INDEX ON events_2024_12 USING hnsw (embedding vector_l2_ops);

-- Query recent events (uses partition pruning)
SELECT * FROM events
WHERE created_at >= '2024-12-01'
ORDER BY embedding <-> $query
LIMIT 10;
```

**Benefits:**
- **Faster builds:** Index smaller partitions
- **Easier maintenance:** Drop old partitions instead of DELETE
- **Better performance:** Partition pruning reduces scan scope

---

## Extension Points and Customization

### Custom Distance Functions

You can add new distance metrics by implementing the function interface:

```c
// Custom distance: Mahalanobis distance
Datum vector_mahalanobis_distance(PG_FUNCTION_ARGS)
{
    Vector *a = PG_GETARG_VECTOR_P(0);
    Vector *b = PG_GETARG_VECTOR_P(1);
    // ... compute Mahalanobis distance with covariance matrix ...
    PG_RETURN_FLOAT8(distance);
}
```

**Register in SQL:**

```sql
CREATE FUNCTION vector_mahalanobis_distance(vector, vector) RETURNS float8
    IMMUTABLE STRICT PARALLEL SAFE LANGUAGE C AS 'custom_extension';

CREATE OPERATOR <~> (
    LEFTARG = vector, RIGHTARG = vector,
    PROCEDURE = vector_mahalanobis_distance
);

CREATE OPERATOR CLASS vector_mahalanobis_ops
    FOR TYPE vector USING hnsw AS
    OPERATOR 1 <~> (vector, vector) FOR ORDER BY float_ops,
    FUNCTION 1 vector_mahalanobis_distance(vector, vector);
```

### Custom Index Parameters

Add new index tuning parameters:

```c
// Custom parameter: dynamic ef_search
DefineCustomIntVariable("hnsw.dynamic_ef",
                        "Adjust ef_search based on result count",
                        NULL, &hnsw_dynamic_ef, 0, 0, 1,
                        PGC_USERSET, 0, NULL, NULL, NULL);
```

**Usage:**

```sql
SET hnsw.dynamic_ef = 1;  -- Enable dynamic adjustment
```

---

## Performance Considerations

### Index Size Estimation

**HNSW index size:**
```
Size ≈ N × (2M + M/2) × (4 bytes + 8 bytes)
     = N × 2.5M × 12 bytes
     = N × 30M bytes

For N=1M, M=16:
Size ≈ 1M × 30 × 16 = 480 MB
```

**IVFFlat index size:**
```
Size ≈ N × (dim × 4 bytes + 16 bytes overhead)
     + lists × (cluster_center_size + metadata)

For N=1M, dim=384, lists=1000:
Size ≈ 1M × (384 × 4 + 16) + 1000 × 1552 ≈ 1.5 GB
```

### Query Performance

**Factors affecting latency:**
1. **`ef_search` / `probes`**: Higher = more accurate, slower
2. **Filtering selectivity**: <10% selectivity → use adaptive ef_search (RFC-0001)
3. **Vector dimensions**: Higher dimensions → slower distance computations
4. **Index cache hit ratio**: Cold cache → 5-10× slower

**Typical latency (warm cache):**
- **HNSW (ef_search=40):** 1-5 ms for 1M vectors
- **IVFFlat (probes=10, lists=1000):** 5-20 ms for 1M vectors

---

## Key Takeaways

1. **Extension architecture:** pgvector leverages PostgreSQL's robust extension API for types, operators, and index methods

2. **Type system flexibility:** Four vector types (vector, halfvec, sparsevec, bit) cover diverse use cases from high-precision to ultra-compact

3. **Index Access Method API:** HNSW and IVFFlat integrate seamlessly via PostgreSQL's AM interface (build, insert, scan, cost estimation)

4. **WAL integration:** Crash recovery and replication work out-of-the-box, but large index rebuilds can be slow

5. **Production patterns:**
   - Normalize vectors for faster cosine similarity
   - Use half-precision for memory savings
   - Combine keyword + vector search for hybrid retrieval
   - Binary quantization for ultra-fast filtering
   - Partition large tables for manageable index builds

6. **Extensibility:** Easy to add custom distance functions and index parameters via C extension or PL/pgSQL

---

## What's Next?

In **Blog 5: Performance Analysis and Optimization**, we'll dive deep into:
- SIMD optimizations and target clones
- Memory layout and cache efficiency
- Parallel build performance
- Query optimization strategies
- Profiling and benchmarking techniques

---

**Further Reading:**
- [PostgreSQL Index Access Method Documentation](https://www.postgresql.org/docs/current/indexam.html)
- [Extension Building](https://www.postgresql.org/docs/current/extend-extensions.html)
- [WAL Internals](https://www.postgresql.org/docs/current/wal-intro.html)

**Code References:**
- Extension init: [`src/vector.c:1140`](https://github.com/pgvector/pgvector/blob/a126c02/src/vector.c#L1140)
- HNSW AM handler: [`src/hnsw.c:598`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnsw.c#L598)
- WAL logging: [`src/hnswinsert.c:45`](https://github.com/pgvector/pgvector/blob/a126c02/src/hnswinsert.c#L45)

---

*Part of the pgvector Deep Dive Series. Continue to [Blog 5: Performance Analysis](./05-performance-optimization.md).*
