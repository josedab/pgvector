# RFC-0006: Vector-Specific Compression

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Performance / Storage Optimization
**Priority:** Long-term (Medium Impact, High Effort)

## Summary

Implement vector-specific compression techniques (Product Quantization, Scalar Quantization) to reduce storage and memory footprint by 2-8× while maintaining search quality. Provide transparent compression/decompression during index operations and optional re-ranking with original vectors.

## Motivation

### Current Problem

**Storage costs are high** for large-scale vector deployments:

**Example:** 10M vectors @ 1536 dimensions (OpenAI ada-002)
- **Full precision (vector):** 10M × 1536 × 4 bytes = 61 GB
- **Half precision (halfvec):** 10M × 1536 × 2 bytes = 31 GB
- **Binary quantization (bit):** 10M × 1536 / 8 bytes = 1.9 GB (but recall drops to ~70%)

**Current solutions:**
1. **halfvec:** 50% savings, minimal recall loss (<1%)
2. **binary_quantize:** 96.8% savings, but recall drops significantly (20-30%)
3. **PostgreSQL TOAST:** Generic compression (10-30% savings, not vector-aware)

**Gap:** No middle ground between halfvec (good recall, moderate savings) and binary (huge savings, poor recall).

### Why This Matters

**Storage costs dominate at scale:**
- 100M vectors @ 1536D = 610 GB (full precision)
- On cloud: $0.10/GB/month = $610/month just for storage
- **With 4× compression:** $150/month (saves $460/month)

**Memory costs even more:**
- RAM is 10× more expensive than storage
- Indexes often need to fit in memory for good performance
- 4× compression → 4× more data fits in memory

### Related Work

**Industry standards:**
- **Faiss:** Product Quantization (PQ), Scalar Quantization (SQ)
- **Pinecone:** Proprietary compression (claimed 10× with <5% recall loss)
- **Weaviate:** PQ with re-ranking
- **Elasticsearch:** Quantization for vectors (recent addition)

**Research:**
- Jegou et al. (2011), "Product Quantization for Nearest Neighbor Search"
- Ge et al. (2013), "Optimized Product Quantization"

## Detailed Design

### Compression Techniques

#### 1. Scalar Quantization (SQ8)

**Concept:** Map 32-bit floats to 8-bit integers.

**Algorithm:**
```python
# Compression
min_val, max_val = vector.min(), vector.max()
scale = (max_val - min_val) / 255
quantized = ((vector - min_val) / scale).astype(uint8)

# Decompression (approximate)
reconstructed = quantized * scale + min_val
```

**Compression ratio:** 4× (32 bits → 8 bits)
**Recall impact:** ~2-5% loss
**Complexity:** Low (simple arithmetic)

**Pros:**
- Fast compression/decompression
- Easy to implement
- Predictable quality

**Cons:**
- Fixed 4× compression (not tunable)
- Doesn't exploit vector structure (each dimension independent)

#### 2. Product Quantization (PQ)

**Concept:** Split vector into subvectors, quantize each with a codebook.

**Algorithm:**
```python
# Training phase (on sample of vectors)
def train_pq(vectors, num_subvectors=8, codebook_size=256):
    subvector_dim = dim // num_subvectors
    codebooks = []

    for i in range(num_subvectors):
        # Extract subvector
        subvectors = vectors[:, i*subvector_dim:(i+1)*subvector_dim]

        # Run k-means to find codebook
        centroids = kmeans(subvectors, k=codebook_size)
        codebooks.append(centroids)

    return codebooks

# Compression
def compress_pq(vector, codebooks):
    codes = []
    for i, codebook in enumerate(codebooks):
        subvector = vector[i*subvector_dim:(i+1)*subvector_dim]
        # Find nearest centroid
        code = argmin(distance(subvector, codebook))
        codes.append(code)
    return codes  # List of uint8

# Decompression
def decompress_pq(codes, codebooks):
    subvectors = [codebook[code] for code, codebook in zip(codes, codebooks)]
    return concatenate(subvectors)
```

**Example:** 1536D vector, 8 subvectors, 256-entry codebook
- Original: 1536 × 4 bytes = 6144 bytes
- Compressed: 8 × 1 byte (code) = 8 bytes
- **Compression ratio: 768×**

**More realistic (with codebook):**
- Compressed codes: 8 bytes
- Codebook storage: 8 × 256 × 192 bytes = 393 KB (shared across all vectors)
- **Effective compression: ~24× for 1M vectors**

**Recall impact:** ~5-15% loss (tunable via num_subvectors, codebook_size)

**Pros:**
- Excellent compression ratio
- Tunable (num_subvectors, codebook_size)
- Distance computation in compressed space (asymmetric distance)

**Cons:**
- Requires training (k-means for each subvector)
- More complex implementation
- Codebook management

### Proposed Implementation

#### Phase 1: Scalar Quantization (SQ8)

**New type:** `vector_sq8`

```sql
-- Create table with SQ8 vectors
CREATE TABLE items (
    id SERIAL PRIMARY KEY,
    embedding vector_sq8(1536)  -- 8-bit quantized
);

-- Insert (auto-compressed)
INSERT INTO items (embedding)
VALUES ('[0.1, 0.2, ..., 0.5]'::vector(1536)::vector_sq8(1536));

-- Query (transparent decompression for distance computation)
SELECT * FROM items
ORDER BY embedding <-> '[0.1, 0.2, ..., 0.5]'::vector(1536)
LIMIT 10;

-- Index (uses compressed representation)
CREATE INDEX ON items USING hnsw (embedding vector_sq8_l2_ops);
```

**Storage:**
```c
typedef struct VectorSQ8
{
    int32 vl_len_;       // Varlena header
    int16 dim;           // Number of dimensions
    float min_val;       // Min value for dequantization
    float scale;         // Scale factor
    uint8 data[FLEXIBLE_ARRAY_MEMBER];  // Quantized values
} VectorSQ8;

// Storage: 8 + 2 + 4 + 4 + dim bytes = dim + 18 bytes
// vs. vector: dim * 4 + 8 bytes
// Compression ratio: ~4× for typical dimensions
```

**Distance computation:**
```c
// Fast approximate distance (in compressed space)
static float
vector_sq8_l2_distance(VectorSQ8 *a, VectorSQ8 *b)
{
    float distance = 0.0;
    for (int i = 0; i < a->dim; i++)
    {
        // Decompress on the fly
        float a_val = a->data[i] * a->scale + a->min_val;
        float b_val = b->data[i] * b->scale + b->min_val;
        float diff = a_val - b_val;
        distance += diff * diff;
    }
    return sqrt(distance);
}
```

**Optimization:** SIMD can process multiple uint8 → float conversions in parallel.

#### Phase 2: Product Quantization (PQ)

**New type:** `vector_pq`

```sql
-- Create table with PQ vectors
CREATE TABLE items (
    id SERIAL PRIMARY KEY,
    embedding vector_pq(1536, 8)  -- 1536D, 8 subvectors
);

-- Train codebook (required before inserts)
SELECT vector_pq_train('items', 'embedding', num_subvectors => 8, codebook_size => 256);

-- Insert (uses trained codebook)
INSERT INTO items (embedding)
VALUES ('[0.1, 0.2, ..., 0.5]'::vector(1536)::vector_pq(1536, 8));
```

**Storage:**
```c
typedef struct VectorPQ
{
    int32 vl_len_;
    int16 dim;
    uint8 num_subvectors;
    uint8 codes[FLEXIBLE_ARRAY_MEMBER];  // num_subvectors bytes
} VectorPQ;

// Codebook stored in index metadata
typedef struct PQCodebook
{
    int num_subvectors;
    int codebook_size;       // Typically 256
    int subvector_dim;
    float *centroids;        // [num_subvectors][codebook_size][subvector_dim]
} PQCodebook;
```

**Asymmetric distance (query vs. compressed DB vector):**
```c
static float
vector_pq_asymmetric_distance(Vector *query, VectorPQ *pq, PQCodebook *codebook)
{
    float distance = 0.0;

    for (int i = 0; i < pq->num_subvectors; i++)
    {
        // Get codebook centroid for this subvector
        uint8 code = pq->codes[i];
        float *centroid = &codebook->centroids[i][code][0];

        // Distance between query subvector and centroid
        for (int j = 0; j < codebook->subvector_dim; j++)
        {
            float diff = query->x[i * codebook->subvector_dim + j] - centroid[j];
            distance += diff * diff;
        }
    }

    return sqrt(distance);
}
```

**Key insight:** Distance computation between uncompressed query and compressed DB vectors is accurate (asymmetric PQ).

### Re-Ranking for Accuracy

**Problem:** Compressed distances have errors. Top-k results may not be exact.

**Solution:** Re-rank top candidates with original (uncompressed) vectors.

```sql
-- Option 1: Store both compressed and original
CREATE TABLE items (
    id SERIAL PRIMARY KEY,
    embedding_compressed vector_sq8(1536),    -- For index
    embedding_original vector(1536)           -- For re-ranking
);

CREATE INDEX ON items USING hnsw (embedding_compressed vector_sq8_l2_ops);

-- Query with re-ranking
WITH compressed_results AS (
    SELECT id, embedding_original
    FROM items
    ORDER BY embedding_compressed <-> '[...]'::vector_sq8
    LIMIT 100  -- Over-fetch
)
SELECT id FROM compressed_results
ORDER BY embedding_original <-> '[...]'::vector
LIMIT 10;  -- Final top-10 with exact distances
```

**Trade-off:**
- **Storage:** 2× (both compressed + original)
- **Recall:** Near-perfect (re-ranking corrects compression errors)
- **Speed:** Slightly slower (extra distance computations for top-100)

**When to use:**
- Critical applications where recall must be >99%
- Storage is less constrained than memory (original can be on disk, compressed in memory)

## Implementation Plan

### Phase 1: Scalar Quantization (4 weeks)
- Week 1: Implement `vector_sq8` type (input/output, storage)
- Week 2: Implement SQ8 distance functions (L2, cosine, inner product)
- Week 3: Add HNSW index support for `vector_sq8`
- Week 4: Testing, benchmarking, documentation

**Files to create/modify:**
- `src/vector_sq8.c` (~800 lines, similar to halfvec.c)
- `src/vector_sq8.h` (type definitions)
- `sql/vector.sql` (SQ8 types, operators, functions)
- Tests: `test/sql/vector_sq8.sql`, `test/t/021_sq8_recall.pl`

### Phase 2: Product Quantization (6 weeks)
- Week 1-2: Implement PQ training (k-means for codebooks)
- Week 3-4: Implement `vector_pq` type and asymmetric distance
- Week 5: Add HNSW index support for `vector_pq`
- Week 6: Testing, benchmarking, documentation

**Files to create/modify:**
- `src/vector_pq.c` (~1500 lines, complex)
- `src/vector_pq.h`
- `src/pq_codebook.c` (codebook management, training)
- `sql/vector.sql` (PQ types, training functions)
- Tests: `test/sql/vector_pq.sql`, `test/t/022_pq_recall.pl`

### Phase 3: Re-Ranking Optimizations (2 weeks)
- Week 1: Optimize re-ranking queries (index hints, hybrid indexes)
- Week 2: Add examples, benchmarks, best practices documentation

**Total Estimated Effort:** ~12 weeks (3 months, one developer)

## Example Usage

### Scenario: Large-Scale Deployment

**Dataset:** 50M vectors @ 1536D (OpenAI ada-002)

**Current (full precision):**
- Storage: 50M × 1536 × 4 = 307 GB
- RAM (for index): ~200 GB (HNSW graph)
- Cost: $30/month storage + $2000/month RAM = $2030/month

**With SQ8 compression:**
- Storage: 50M × (1536 + 18) = 78 GB (4× compression)
- RAM: ~55 GB (compressed vectors + graph)
- Cost: $8/month storage + $550/month RAM = $558/month
- **Savings: $1472/month (72% reduction)**

**With PQ (8 subvectors):**
- Storage: 50M × 8 bytes = 400 MB (codes) + 393 KB (codebook) ≈ 0.4 GB
- RAM: ~20 GB (compressed vectors + graph)
- Cost: $0.04/month storage + $200/month RAM = $200/month
- **Savings: $1830/month (90% reduction)**

**Recall impact:**
- SQ8: ~97% recall (2-3% loss)
- PQ: ~92% recall (8% loss, acceptable for many use cases)
- PQ + re-ranking (top-100): ~99% recall (nearly perfect)

## Backwards Compatibility

**Fully compatible.** New types (`vector_sq8`, `vector_pq`) are additive. Existing `vector`, `halfvec`, `sparsevec`, `bit` types unaffected.

**Migration path:**
```sql
-- Gradual migration
ALTER TABLE items ADD COLUMN embedding_sq8 vector_sq8(1536);
UPDATE items SET embedding_sq8 = embedding::vector_sq8(1536);
-- Test thoroughly, then drop original column
```

## Alternatives Considered

### Alternative 1: TOAST-Based Compression

**Idea:** Rely on PostgreSQL's built-in TOAST compression (LZ4, pglz).

**Why rejected:**
- Generic compression doesn't understand vector structure
- Only 10-30% compression (vs. 4-24× for SQ/PQ)
- Compression/decompression overhead on every access

### Alternative 2: External Compression Libraries

**Idea:** Integrate libraries like zstd, blosc.

**Why rejected:**
- Adds external dependencies (against pgvector philosophy)
- Generic compression still inferior to vector-specific methods

### Alternative 3: Learned Compression

**Idea:** Use neural networks to learn optimal compression for each dataset.

**Why rejected:**
- Extremely complex (requires ML framework)
- Hard to implement in C
- Overkill for most use cases
- PQ is already near-optimal for vectors

## Open Questions

1. **Should we support symmetric PQ distance?**
   - **Symmetric:** Both query and DB vectors compressed (faster, less accurate)
   - **Asymmetric:** Query uncompressed (slower, more accurate)
   - **Recommendation:** Start with asymmetric (better quality), add symmetric if demand exists

2. **How to handle codebook updates?**
   - **Options:**
     a) Immutable codebook (rebuild index to retrain)
     b) Online codebook updates (complex, may degrade quality)
   - **Recommendation:** Start with immutable (simpler), revisit if needed

3. **Should compression be automatic?**
   - **Idea:** Automatically compress when vector size > threshold
   - **Concern:** Surprising behavior, hard to debug
   - **Recommendation:** Explicit types (`vector_sq8`, `vector_pq`) for clarity

4. **GPU acceleration for PQ training?**
   - **Benefit:** 10-100× faster k-means
   - **Cost:** Requires CUDA/OpenCL, complicates deployment
   - **Recommendation:** CPU-only initially, GPU as optional extension later

## Success Criteria

**Measurable goals:**
- ✅ **SQ8 compression:** 3.5-4× storage reduction with <3% recall loss
- ✅ **PQ compression:** 20-30× storage reduction with <10% recall loss
- ✅ **PQ + re-ranking:** <2% recall loss (comparable to halfvec)
- ✅ **Performance:** Distance computation <2× slower than uncompressed (SIMD helps)
- ✅ **Adoption:** 20%+ of large deployments (>10M vectors) use compression

**Benchmarks:**
- Test on SIFT-1M, GloVe-1.2M, OpenAI-synthetic-10M
- Measure recall@10, recall@100 for each compression level
- Compare with Faiss PQ implementation (should be within 2% recall)

## References

- **Jegou et al. (2011):** ["Product Quantization for Nearest Neighbor Search"](https://hal.inria.fr/inria-00514462/document)
- **Ge et al. (2013):** ["Optimized Product Quantization"](https://www.cv-foundation.org/openaccess/content_cvpr_2013/papers/Ge_Optimized_Product_Quantization_2013_CVPR_paper.pdf)
- **Faiss PQ documentation:** [Product Quantization in Faiss](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes#pq-codes)

---

**Implementation Status:** Draft - Requires compression expertise

**Next Steps:**
1. Prototype SQ8 type and distance functions
2. Benchmark recall vs. compression on SIFT-1M
3. Evaluate community interest (large-scale users)
4. If validated, proceed with full implementation

**Estimated Release:** pgvector 0.10.0 or 1.0.0 (major feature)

**Risk Assessment:**
- **Medium complexity:** PQ training requires careful k-means implementation
- **Testing burden:** Must validate recall across many datasets
- **Documentation:** Users need guidance on when to use each compression level
