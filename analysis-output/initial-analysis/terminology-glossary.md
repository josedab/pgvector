# pgvector Terminology Glossary

**Analysis Commit:** `a126c02184326287f8024bfce4c43d4e2fa099aa`

## General Vector Search Terms

### ANN (Approximate Nearest Neighbor)
A class of algorithms that trade perfect accuracy for speed when finding similar vectors. Instead of checking every vector (exact search), ANN algorithms use index structures to quickly find vectors that are *probably* the closest matches.

**In pgvector:** Both HNSW and IVFFlat are ANN algorithms.

### Embedding
A numerical representation of data (text, images, audio, etc.) as a vector. Created by machine learning models.

**Example:** OpenAI's text-embedding-ada-002 produces 1536-dimensional vectors.

**In pgvector:** Stored as `vector(1536)` type.

### Distance Metric
A function that quantifies how similar or dissimilar two vectors are.

**pgvector supports:**
- **L2 (Euclidean):** `<->` - Geometric distance
- **Inner Product:** `<#>` - Dot product (negative, for ASC ordering)
- **Cosine:** `<=>` - Angle between vectors
- **L1 (Manhattan/Taxicab):** `<+>` - Sum of absolute differences
- **Hamming:** `<~>` - Bit differences (binary vectors)
- **Jaccard:** `<%>` - Set similarity (binary vectors)

### Dimensionality
The number of elements in a vector. Higher dimensions can capture more information but increase storage and computation.

**pgvector limits:**
- `vector`: 16,000 dimensions
- `halfvec`: 16,000 dimensions
- HNSW index: 2,000 dimensions (standard), 4,000 (halfvec)
- IVFFlat index: 2,000 dimensions (standard), 4,000 (halfvec)

### Recall
The percentage of true nearest neighbors returned by an ANN search.

**Example:** If exact search returns items [A, B, C, D, E] but HNSW returns [A, B, C, F, G], recall = 3/5 = 60%.

**pgvector defaults:**
- HNSW (ef_search=40): ~95% recall
- IVFFlat (probes=1): ~70-80% recall

### Normalization
Scaling vectors to have unit length (L2 norm = 1). Enables using inner product for cosine similarity.

**pgvector function:** `l2_normalize(vector)` → normalized vector

**Why:** Normalized vectors allow `<#>` (inner product) to be used instead of `<=>` (cosine), which is faster.

## pgvector-Specific Terms

### Vector Types

#### `vector`
Standard 32-bit floating-point vector type. Default choice for most use cases.

**Storage:** `4 × dimensions + 8` bytes
**Max dimensions:** 16,000
**Example:** `vector(3)` stores `[1.0, 2.5, -3.7]`

#### `halfvec`
Half-precision (16-bit) floating-point vector type. 50% memory savings with minimal accuracy loss.

**Storage:** `2 × dimensions + 8` bytes
**Max dimensions:** 16,000
**Example:** `halfvec(3)` stores `[1.0, 2.5, -3.7]` at lower precision

**Use case:** Large datasets where memory is constrained.

#### `sparsevec`
Sparse vector representation storing only non-zero elements. Efficient for high-dimensional vectors with few non-zero values.

**Storage:** `8 × non-zero elements + 16` bytes
**Max non-zero elements:** 16,000
**Max dimensions:** 1 billion
**Format:** `{index1:value1,index2:value2}/dimensions`
**Example:** `'{1:3.0,3:5.0,5:7.0}/5'` represents `[0, 3, 0, 5, 0, 7, 0, ...]`

**Use case:** Text embeddings with sparse features (TF-IDF, BM25).

#### `bit`
Binary vector type (reuses PostgreSQL's native `bit` type). Each element is 0 or 1.

**Storage:** `dimensions / 8 + 8` bytes
**Max dimensions:** 64,000 (HNSW index limit)
**Example:** `bit(8)` stores `'10110010'`

**Use case:** Image hashing, binary embeddings (e.g., SimHash, perceptual hashes).

### Index Types

#### HNSW (Hierarchical Navigable Small World)
A graph-based index that organizes vectors into a multi-layer graph. Each node connects to M neighbors, forming "highways" for fast traversal.

**Key idea:** Start search at the top layer (sparse, long-distance connections), progressively refine through lower layers.

**Characteristics:**
- **Search:** O(log N) complexity
- **Recall:** Excellent (95-99%+ with proper tuning)
- **Memory:** High (stores full graph)
- **Build:** Slower but incremental
- **Best for:** High recall requirements, sufficient memory

**Parameters:**
- `m`: Max connections per layer (default 16)
- `ef_construction`: Candidate list size during build (default 64)
- `hnsw.ef_search`: Candidate list size during search (default 40)

#### IVFFlat (Inverted File with Flat Storage)
A clustering-based index that partitions vectors into `lists` clusters using k-means. Search probes the closest clusters.

**Key idea:** Coarse filter (find relevant clusters) + fine filter (brute-force within clusters).

**Characteristics:**
- **Search:** O(N / lists × probes) complexity
- **Recall:** Good (70-95% depending on probes)
- **Memory:** Low (only stores centroids)
- **Build:** Faster but requires k-means training
- **Best for:** Memory-constrained environments, large result sets

**Parameters:**
- `lists`: Number of clusters (default 100, recommended `sqrt(N)`)
- `ivfflat.probes`: Number of clusters to search (default 1)

### PostgreSQL Integration Terms

#### Extension
A package that adds functionality to PostgreSQL. Installed via `CREATE EXTENSION vector;`

**pgvector is an extension,** not a fork or separate database.

#### Index Access Method (AM)
PostgreSQL's pluggable index interface. pgvector registers two AMs: `hnsw` and `ivfflat`.

**Example:** `CREATE INDEX ON items USING hnsw (embedding vector_l2_ops);`

#### Operator Class (opclass)
Defines which operators an index supports. pgvector provides operator classes for each distance metric × vector type combination.

**Examples:**
- `vector_l2_ops`: L2 distance for `vector` type
- `halfvec_cosine_ops`: Cosine distance for `halfvec` type
- `bit_hamming_ops`: Hamming distance for `bit` type

#### WAL (Write-Ahead Log)
PostgreSQL's transaction log. All pgvector index changes are WAL-logged, enabling:
- **Crash recovery:** Replay WAL after a crash
- **Replication:** Stream changes to replicas
- **Point-in-time recovery:** Restore to any previous state

#### MVCC (Multi-Version Concurrency Control)
PostgreSQL's concurrency mechanism. Each transaction sees a consistent snapshot. pgvector respects MVCC for index scans.

#### Parallel Build
Building an index using multiple worker processes. pgvector supports this for both HNSW and IVFFlat via shared memory coordination.

**Configuration:** `SET max_parallel_maintenance_workers = 7;`

#### VACUUM
PostgreSQL's cleanup process. Removes dead tuples (deleted/updated rows) and reclaims space. pgvector provides custom vacuum logic for HNSW and IVFFlat.

**Tip:** For HNSW, run `REINDEX` before `VACUUM` for better performance.

### HNSW-Specific Terms

#### Element
A node in the HNSW graph representing one vector. Stored as `HnswElementData` in memory.

**Contains:**
- Vector data
- Heap tuple IDs (for robustness against updates)
- Level (hierarchy position)
- Neighbor lists (one per level)

#### Layer / Level
HNSW is hierarchical. Level 0 contains all vectors, higher levels contain progressively fewer (exponentially decreasing).

**Level assignment:** Probabilistic, based on `ml = 1 / log(m)`.

**Example:** m=16, ml ≈ 0.36
- Level 0: 100% of vectors
- Level 1: ~36% of vectors
- Level 2: ~13% of vectors
- ...

#### M (Connectivity Parameter)
Maximum number of bidirectional connections each element maintains in layers above level 0. Level 0 has `2 × M` connections.

**Tradeoff:**
- **Higher M:** Better recall, more memory, slower inserts
- **Lower M:** Less memory, faster inserts, lower recall

**Default:** 16 (good balance for most use cases)

#### ef_construction
Size of the dynamic candidate list during index construction. Controls build quality.

**Tradeoff:**
- **Higher:** Better graph quality (higher recall), slower build
- **Lower:** Faster build, potentially lower recall

**Default:** 64

#### ef_search (hnsw.ef_search)
Size of the dynamic candidate list during search. Runtime parameter (can be changed per query).

**Tradeoff:**
- **Higher:** Better recall, slower search
- **Lower:** Faster search, lower recall

**Default:** 40 (95%+ recall for many datasets)

**Usage:** `SET hnsw.ef_search = 100;` before a query.

#### Greedy Search
HNSW's search strategy. Start at entry point, iteratively move to the closest unseen neighbor until no closer neighbors exist.

**Key optimization:** Search starts at the top layer, quickly narrowing down the search region.

#### Entry Point
The starting node for all HNSW searches. Typically the node with the highest level.

**Stored in:** Meta page (`HnswMetaPageData.entryBlkno`, `entryOffno`)

#### Neighbor Selection Heuristic
Algorithm for choosing which M neighbors to keep when inserting a new element. pgvector uses the heuristic from the original HNSW paper.

**Goal:** Maintain small-world properties (short paths between any two nodes).

#### Iterative Scan (HNSW)
Pgvector 0.8.0+ feature. When filtering reduces results below LIMIT, automatically increases `ef_search` to find more matches.

**Modes:**
- `hnsw.iterative_scan = strict_order`: Maintains exact distance ordering
- `hnsw.iterative_scan = relaxed_order`: Allows slight reordering for better recall

**Limit:** `hnsw.max_scan_tuples` (default 20,000)

### IVFFlat-Specific Terms

#### List / Cluster
A partition of vectors sharing the same nearest centroid. IVFFlat divides the dataset into `lists` clusters.

**Example:** `lists=100` creates 100 clusters via k-means.

#### Centroid
The representative vector for a cluster. Computed as the mean of all vectors assigned to that cluster.

**Storage:** `IvfflatListData` contains `startPage`, `insertPage`, and `center` (the centroid vector).

#### K-means
Clustering algorithm used to find centroids. Iteratively assigns vectors to nearest centroid, then recomputes centroids.

**pgvector implementation:**
- **Algorithm:** Elkan's k-means with triangle inequality optimization
- **Initialization:** k-means++ for better convergence
- **Parallelization:** Supported via shared memory

#### Lists (Parameter)
Number of clusters to create. More lists = finer partitioning = faster search but potentially lower recall.

**Recommended:**
- Small datasets (<1M rows): `rows / 1000`
- Large datasets (>1M rows): `sqrt(rows)`

**Default:** 100

#### Probes (ivfflat.probes)
Number of nearest clusters to search. Runtime parameter.

**Tradeoff:**
- **Higher:** Better recall (searches more clusters), slower
- **Lower:** Faster (searches fewer clusters), lower recall

**Recommended:** `sqrt(lists)` for 90%+ recall

**Default:** 1 (searches only the nearest cluster)

#### Sampling
IVFFlat samples a subset of vectors for k-means training (instead of using all vectors). Reduces build time for large datasets.

**Method:** Reservoir sampling (random, unbiased)

**Size:** Targets ~50,000 samples or 10% of dataset (whichever is smaller)

#### Iterative Scan (IVFFlat)
Pgvector 0.8.0+ feature. When filtering reduces results, automatically increases `probes` to search more clusters.

**Mode:** `ivfflat.iterative_scan = relaxed_order` (only relaxed order supported)

**Limit:** `ivfflat.max_probes` (default: unlimited, respects `lists` parameter)

### Performance Tuning Terms

#### maintenance_work_mem
PostgreSQL setting controlling memory for index builds. HNSW benefits significantly from higher values.

**Recommendation:** Set to size of graph (or as high as possible without exhausting server RAM).

**Example:** `SET maintenance_work_mem = '8GB';` before `CREATE INDEX`.

**Notice:** pgvector warns when graph no longer fits in `maintenance_work_mem`.

#### work_mem
PostgreSQL setting controlling memory for query operations. Used by IVFFlat for sorting results.

**Recommendation:** Increase for better IVFFlat search performance.

#### max_parallel_maintenance_workers
Number of parallel workers for index builds. Both HNSW and IVFFlat support parallel builds.

**Example:** `SET max_parallel_maintenance_workers = 7;` (8 workers total including leader)

#### max_parallel_workers_per_gather
Number of parallel workers for table scans (exact search without an index).

**Example:** `SET max_parallel_workers_per_gather = 4;` for faster exact search.

#### shared_preload_libraries
PostgreSQL setting for loading extensions at server startup. Not required for pgvector but can be used.

#### pg_stat_statements
PostgreSQL extension for tracking query performance. Useful for monitoring pgvector query patterns.

**Usage:** Identify slow queries, tune parameters.

### Code-Level Terms (Internal)

#### Varlena
PostgreSQL's variable-length data type format. All pgvector types use varlena.

**Structure:** 4-byte header (`vl_len_`) + data

#### Typmod
Type modifier specifying dimensions. `vector(3)` has typmod=3, `vector` (unspecified) has typmod=-1.

#### Datum
PostgreSQL's opaque data value. All SQL-visible values are passed as `Datum`.

#### TOAST (The Oversized-Attribute Storage Technique)
PostgreSQL's mechanism for storing large values out-of-line. pgvector vectors use `EXTERNAL` storage (always TOAST for large vectors).

#### PGXS (PostgreSQL Extension Building Infrastructure)
Build system for PostgreSQL extensions. pgvector's `Makefile` uses PGXS.

#### Relative Pointer (relptr)
Pointer stored as an offset from a base address. Enables shared memory structures to be accessed from different process address spaces.

**pgvector use:** HNSW graph in shared memory during parallel builds.

#### Generic WAL
Simplified WAL logging for extensions. pgvector uses this for HNSW and IVFFlat.

**Benefit:** Automatic redo logic, no custom redo handler needed.

#### Pairing Heap
Priority queue data structure used in HNSW and IVFFlat for candidate lists.

**Library:** `lib/pairingheap.h` (PostgreSQL core)

#### Simplehash
Hash table implementation from PostgreSQL core. pgvector uses this for visited sets in HNSW search.

**Instances:**
- `tidhash`: Hash by tuple ID
- `pointerhash`: Hash by memory address (in-memory graph)
- `offsethash`: Hash by offset (shared memory graph)

#### Target Clones (CPU Dispatching)
Compiler feature generating multiple versions of a function for different CPU instruction sets. Runtime selects the best version.

**pgvector use:** Distance functions compiled for default, SSE, AVX, AVX2, AVX-512, FMA.

**Example:** `__attribute__((target_clones("default", "fma")))`

**Benefit:** 2-4× speedup on modern CPUs without manual assembly.

## Acronyms

| Acronym | Full Form |
|---------|-----------|
| ANN | Approximate Nearest Neighbor |
| HNSW | Hierarchical Navigable Small World |
| IVF | Inverted File |
| WAL | Write-Ahead Log |
| MVCC | Multi-Version Concurrency Control |
| TOAST | The Oversized-Attribute Storage Technique |
| PGXS | PostgreSQL Extension Building Infrastructure |
| SIMD | Single Instruction, Multiple Data |
| AVX | Advanced Vector Extensions (Intel/AMD SIMD) |
| FMA | Fused Multiply-Add (CPU instruction) |
| TAP | Test Anything Protocol |
| AM | Access Method (index type) |
| GUC | Grand Unified Configuration (PostgreSQL settings) |

## Operator Reference

| Operator | Name | Distance Metric | Types |
|----------|------|-----------------|-------|
| `<->` | L2 distance | Euclidean | vector, halfvec, sparsevec |
| `<#>` | Negative inner product | Dot product (×-1) | vector, halfvec, sparsevec |
| `<=>` | Cosine distance | 1 - cosine similarity | vector, halfvec, sparsevec |
| `<+>` | L1 distance | Manhattan/Taxicab | vector, halfvec, sparsevec |
| `<~>` | Hamming distance | Bit differences | bit |
| `<%>` | Jaccard distance | 1 - Jaccard similarity | bit |
| `+` | Element-wise addition | Vector addition | vector, halfvec |
| `-` | Element-wise subtraction | Vector subtraction | vector, halfvec |
| `*` | Element-wise multiplication | Hadamard product | vector, halfvec |
| `\|\|` | Concatenation | Join vectors | vector, halfvec |

## Common Patterns

### Normalized Vectors + Inner Product
For unit-length vectors, inner product equals cosine similarity (but faster).

```sql
-- Normalize vectors
ALTER TABLE items ADD COLUMN embedding_norm vector(1536);
UPDATE items SET embedding_norm = l2_normalize(embedding);

-- Use inner product (faster than cosine)
CREATE INDEX ON items USING hnsw (embedding_norm vector_ip_ops);
SELECT * FROM items ORDER BY embedding_norm <#> l2_normalize('[...]') LIMIT 5;
```

### Half-Precision Indexing
Index vectors at half-precision to save memory while querying at full precision.

```sql
CREATE INDEX ON items USING hnsw ((embedding::halfvec(1536)) halfvec_l2_ops);
SELECT * FROM items ORDER BY embedding::halfvec(1536) <-> '[...]'::halfvec LIMIT 5;
```

### Binary Quantization
Convert full-precision vectors to binary for 32× compression.

```sql
CREATE INDEX ON items USING hnsw ((binary_quantize(embedding)::bit(1536)) bit_hamming_ops);
SELECT * FROM items ORDER BY binary_quantize(embedding)::bit(1536) <~> binary_quantize('[...]') LIMIT 20;
```

### Re-Ranking
Use approximate index for initial filtering, then re-rank with exact distance.

```sql
SELECT * FROM (
    SELECT * FROM items ORDER BY embedding <=> '[...]' LIMIT 20
) ORDER BY embedding <=> '[...]' LIMIT 5;  -- Re-rank top 20
```

## Glossary Quick Reference

**For Users:**
- Start with `vector` type + HNSW index (best defaults)
- Use `halfvec` if memory-constrained
- Use `sparsevec` for sparse data (e.g., TF-IDF)
- Use `bit` for binary embeddings (e.g., image hashes)
- Tune `hnsw.ef_search` (recall vs. speed) or `ivfflat.probes`

**For Developers:**
- Core types: `vector.c`, `halfvec.c`, `sparsevec.c`, `bitvec.c`
- HNSW implementation: `hnsw*.c` (6 files)
- IVFFlat implementation: `ivfflat*.c` (7 files)
- Entry point: `vector.c:_PG_init()`
- SQL definitions: `sql/vector.sql`

**For DBAs:**
- Monitor: `pg_stat_statements`, `EXPLAIN ANALYZE`
- Tune: `maintenance_work_mem`, `max_parallel_maintenance_workers`, `hnsw.ef_search`, `ivfflat.probes`
- Vacuum: HNSW benefits from `REINDEX` before `VACUUM`
- Replicate: WAL-logged, works with streaming replication

This glossary covers pgvector-specific terminology and concepts. For general PostgreSQL terms, see the [official PostgreSQL documentation](https://www.postgresql.org/docs/current/).
