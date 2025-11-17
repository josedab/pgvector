# RFC-0004: Integrated Benchmarking Suite

**Status:** Draft
**Author:** Analysis Team
**Created:** 2025-11-16
**Category:** Quality / Transparency
**Priority:** Quick Win (Low Impact, Low Effort)

## Summary

Add an integrated benchmarking suite to pgvector that allows users to easily measure and compare index performance (recall, QPS, build time) on their own datasets. Provide standardized benchmark scripts and result reporting for transparency and reproducibility.

## Motivation

### Current Problem

**No built-in benchmarking tools.** Users must:
- Write custom scripts to measure recall
- Manually compare HNSW vs. IVFFlat
- Guess at optimal parameters (M, ef_search, lists, probes)
- Rely on published benchmarks that may not match their data distribution

**Example workflow (manual):**
```sql
-- 1. Build exact results (slow!)
CREATE TEMP TABLE exact_results AS
SELECT id, embedding <-> '[query]' AS dist
FROM items ORDER BY dist LIMIT 100;

-- 2. Build index results
SET hnsw.ef_search = 40;
CREATE TEMP TABLE index_results AS
SELECT id, embedding <-> '[query]' AS dist
FROM items ORDER BY dist LIMIT 100;

-- 3. Manually compute recall
SELECT COUNT(*) * 1.0 / 100 AS recall
FROM index_results
WHERE id IN (SELECT id FROM exact_results);

-- Repeat for different parameters...
```

**Pain points:**
- Time-consuming (hours to benchmark properly)
- Error-prone (easy to make mistakes)
- Not standardized (can't compare with others' results)

### Why This Matters

- **Parameter tuning:** Users need data to make informed decisions
- **Transparency:** Published benchmarks should be reproducible
- **Trust:** Users want to validate pgvector's claims (95%+ recall, O(log N) search)

## Detailed Design

### 1. Benchmark Command-Line Tool

**Script:** `benchmark/pgvector_bench.py`

```bash
# Install
pip install psycopg2 numpy

# Run benchmark
python benchmark/pgvector_bench.py \
  --host localhost \
  --database mydb \
  --table items \
  --column embedding \
  --queries 100 \
  --output results.json
```

**Features:**
- Measures recall (vs. exact search)
- Measures QPS (queries per second)
- Measures build time
- Tests multiple parameter combinations
- Outputs structured JSON for analysis

### 2. Benchmark Scenarios

**Included benchmarks:**

#### Scenario 1: HNSW Parameter Sweep
Test recall/QPS for different (M, ef_construction, ef_search) combinations.

```yaml
scenarios:
  - name: "HNSW M sweep"
    index_type: hnsw
    parameters:
      m: [8, 16, 32, 64]
      ef_construction: [64]
      ef_search: [40, 100, 200]
    metrics: [recall, qps, build_time]
```

#### Scenario 2: IVFFlat Parameter Sweep
Test recall/QPS for different (lists, probes) combinations.

```yaml
scenarios:
  - name: "IVFFlat probes sweep"
    index_type: ivfflat
    parameters:
      lists: [100, 1000, 5000]
      probes: [1, 10, 50, 100]
    metrics: [recall, qps, build_time]
```

#### Scenario 3: HNSW vs. IVFFlat Comparison
Head-to-head comparison with recommended defaults.

```yaml
scenarios:
  - name: "HNSW vs IVFFlat"
    compare:
      - index: hnsw
        params: {m: 16, ef_construction: 64, ef_search: 40}
      - index: ivfflat
        params: {lists: 1000, probes: 10}
```

#### Scenario 4: Filtering Impact
Measure recall degradation with filtering (WHERE clauses).

```yaml
scenarios:
  - name: "Filtering selectivity"
    index_type: hnsw
    filters:
      - selectivity: [0.01, 0.05, 0.1, 0.5, 1.0]
    metrics: [recall, results_returned]
```

### 3. Benchmark Output Format

**JSON output:**
```json
{
  "metadata": {
    "pgvector_version": "0.8.1",
    "postgres_version": "16.1",
    "dataset": {
      "table": "items",
      "rows": 1000000,
      "dimensions": 1536,
      "vector_type": "vector"
    },
    "hardware": {
      "cpu": "Intel Xeon E5-2680 v4 @ 2.40GHz",
      "cores": 8,
      "ram_gb": 64
    },
    "timestamp": "2025-11-16T10:30:00Z"
  },
  "results": [
    {
      "scenario": "HNSW M sweep",
      "index_type": "hnsw",
      "parameters": {
        "m": 16,
        "ef_construction": 64,
        "ef_search": 40
      },
      "metrics": {
        "recall@10": 0.952,
        "recall@100": 0.948,
        "qps": 1250.3,
        "p50_latency_ms": 0.78,
        "p99_latency_ms": 1.92,
        "build_time_s": 1820.5,
        "index_size_mb": 2048
      }
    },
    // ... more results
  ]
}
```

### 4. Visualization Dashboard

**Script:** `benchmark/visualize.py`

```bash
# Generate HTML report
python benchmark/visualize.py results.json --output report.html
```

**Report includes:**
- Recall vs. QPS scatter plots
- Parameter sensitivity charts
- Build time comparison bars
- Filtering impact graphs

**Example visualizations:**
- **Recall-QPS Frontier:** Shows Pareto frontier of parameter combinations
- **Build Time vs. Recall:** Helps choose build parameters
- **Filtering Degradation:** Shows how recall drops with filtering

### 5. Standard Benchmark Datasets

**Provide reference datasets for reproducibility:**

```
benchmark/datasets/
├── sift-128d-10k.sql.gz       # SIFT descriptors (128D, 10k vectors)
├── glove-100d-100k.sql.gz     # GloVe embeddings (100D, 100k vectors)
├── openai-1536d-1m.sql.gz     # OpenAI ada-002 (1536D, 1M vectors, synthetic)
└── README.md                   # Dataset descriptions, citations
```

**Usage:**
```bash
# Load benchmark dataset
gunzip -c benchmark/datasets/sift-128d-10k.sql.gz | psql mydb

# Run standard benchmark
python benchmark/pgvector_bench.py \
  --dataset sift-128d-10k \
  --scenarios all \
  --output sift_results.json
```

**Benefit:** Users can compare their results with published baselines.

## Implementation Plan

### Phase 1: Core Benchmark Script (3 days)
- [ ] Implement `pgvector_bench.py` Python script
- [ ] Add recall measurement (exact vs. approximate)
- [ ] Add QPS measurement (multi-threaded queries)
- [ ] Add build time measurement
- [ ] Output JSON results

**Files to create:**
- `benchmark/pgvector_bench.py` (~500 lines)
- `benchmark/requirements.txt` (dependencies)
- `benchmark/README.md` (usage guide)

### Phase 2: Benchmark Scenarios (2 days)
- [ ] Define YAML scenario format
- [ ] Implement scenario runner
- [ ] Add standard scenarios (HNSW sweep, IVFFlat sweep, comparison)
- [ ] Add filtering scenario

**Files to create:**
- `benchmark/scenarios/hnsw_sweep.yaml`
- `benchmark/scenarios/ivfflat_sweep.yaml`
- `benchmark/scenarios/comparison.yaml`
- `benchmark/scenarios/filtering.yaml`

### Phase 3: Visualization (2 days)
- [ ] Implement `visualize.py` script
- [ ] Generate HTML report with charts (using plotly/matplotlib)
- [ ] Add recall-QPS frontier plot
- [ ] Add parameter sensitivity charts

**Files to create:**
- `benchmark/visualize.py` (~300 lines)
- `benchmark/templates/report.html` (HTML template)

### Phase 4: Reference Datasets (1 day)
- [ ] Download/generate SIFT-128D dataset
- [ ] Download/generate GloVe-100D dataset
- [ ] Generate synthetic OpenAI-1536D dataset
- [ ] Compress and package
- [ ] Document dataset sources and licenses

**Files to create:**
- `benchmark/datasets/*.sql.gz` (compressed SQL dumps)
- `benchmark/datasets/README.md` (dataset documentation)

**Total Estimated Effort:** ~1-1.5 weeks (one developer)

## Example Usage

### Scenario: Tuning HNSW for Your Dataset

**Step 1:** Run parameter sweep
```bash
python benchmark/pgvector_bench.py \
  --table products \
  --column embedding \
  --scenario hnsw_sweep \
  --output products_sweep.json
```

**Step 2:** Visualize results
```bash
python benchmark/visualize.py products_sweep.json
```

**Step 3:** Analyze report
```
Open products_sweep.html in browser

Findings:
- M=16, ef_search=40: 95.2% recall @ 1250 QPS
- M=32, ef_search=40: 97.1% recall @ 1100 QPS
- M=16, ef_search=100: 98.5% recall @ 580 QPS

Recommendation: Use M=16, ef_search=100 for your use case (high recall requirement)
```

**Step 4:** Apply optimal parameters
```sql
CREATE INDEX products_embedding_idx ON products
USING hnsw (embedding vector_l2_ops)
WITH (m = 16, ef_construction = 64);

SET hnsw.ef_search = 100;
```

## Backwards Compatibility

**Fully compatible.** Benchmarking tools are optional add-ons, no changes to pgvector itself.

## Alternatives Considered

### Alternative 1: Separate Benchmark Repository

**Idea:** Maintain benchmarks in a separate `pgvector-benchmarks` repo.

**Why rejected:**
- Harder for users to discover
- May diverge from main repo
- Better to have everything in one place

### Alternative 2: PostgreSQL Extension for Benchmarking

**Idea:** Implement benchmarking as SQL functions.

**Why rejected:**
- Python scripts are more flexible (visualization, multi-threading)
- Easier to distribute (no compilation required)
- Can work across multiple PostgreSQL versions

### Alternative 3: Use Existing ANN Benchmark Tools

**Idea:** Integrate with ann-benchmarks.com infrastructure.

**Why rejected:**
- ann-benchmarks is Python-focused, not PostgreSQL
- Doesn't test PostgreSQL-specific features (transactions, filtering)
- Still useful for cross-database comparison, but pgvector needs its own tools

## Open Questions

1. **Should we include benchmarks in CI?**
   - **Proposal:** Run lightweight benchmarks on PRs (10k dataset) to catch regressions
   - **Benefit:** Ensures performance doesn't degrade over time

2. **How to handle different hardware?**
   - **Proposal:** Normalize by CPU/RAM in metadata, provide scaling factors
   - **Alternative:** Just document hardware, let users interpret

3. **Should we benchmark memory usage?**
   - **Proposal:** Add memory profiling (RSS, index size on disk)
   - **Benefit:** Helps users estimate infrastructure needs

4. **How to test very large datasets (100M+ vectors)?**
   - **Proposal:** Provide scripts to generate synthetic data at scale
   - **Reality:** Most users won't run 100M benchmarks locally (too slow)

## Success Criteria

**Measurable goals:**
- ✅ **Adoption:** 40%+ of users run benchmarks before production deployment
- ✅ **Issue reduction:** 30% fewer "what parameters should I use?" questions
- ✅ **Reproducibility:** Published benchmarks reproducible within ±5%
- ✅ **Community contributions:** Users share benchmark results for their datasets

**Deliverables:**
- Benchmark scripts in `benchmark/` directory
- 4+ standard scenarios
- 3+ reference datasets
- HTML visualization report
- Documentation in README

## References

- **ann-benchmarks.com:** Cross-database ANN benchmarking project
- **Faiss benchmarks:** [Facebook's benchmark methodology](https://github.com/facebookresearch/faiss/wiki/Comparing-indexes)
- **Weaviate benchmarks:** [Vector search benchmarking best practices](https://weaviate.io/developers/weaviate/benchmarks)

---

**Implementation Status:** Draft - Ready for prototyping

**Next Steps:**
1. Prototype recall measurement script
2. Validate on SIFT-128D dataset
3. Gather community feedback on scenarios
4. Package as pip-installable tool

**Estimated Release:** pgvector 0.9.0 (or sooner as add-on)

**License Considerations:** Benchmark datasets must have permissive licenses (MIT, Apache, CC0). SIFT and GloVe are research-friendly.
