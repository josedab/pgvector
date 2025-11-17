# pgvector Benchmarking Suite

Comprehensive benchmarking tools for pgvector that help you measure and optimize index performance on your own datasets.

## Overview

The pgvector benchmarking suite provides:

- **Automated benchmarking** - Measure recall, QPS, latency, and build time
- **Parameter sweeps** - Test multiple configurations automatically
- **Visual reports** - Generate interactive HTML reports with charts
- **Reference datasets** - Synthetic datasets for reproducible testing
- **Scenario-based testing** - Pre-configured benchmarks for common use cases

## Quick Start

### Installation

```bash
# Install dependencies
cd benchmark
pip install -r requirements.txt
```

### Basic Benchmark

```bash
# 1. Create a test dataset
python generate_dataset.py --preset sift-small

# 2. Run a simple benchmark
python pgvector_bench.py \
  --table sift_10k \
  --index hnsw \
  --output results.json

# 3. Visualize results
python visualize.py results.json --output report.html

# 4. Open report in browser
# Open report.html to see your results
```

## Core Tools

### 1. pgvector_bench.py

Main benchmarking script that measures index performance.

**Basic usage:**
```bash
python pgvector_bench.py --table my_vectors --column embedding --output results.json
```

**With custom parameters:**
```bash
python pgvector_bench.py \
  --table my_vectors \
  --index hnsw \
  --m 16 \
  --ef-construction 64 \
  --ef-search 100 \
  --queries 100 \
  --output results.json
```

**Using scenario files:**
```bash
python pgvector_bench.py \
  --scenario scenarios/hnsw_sweep.yaml \
  --table my_vectors \
  --output sweep_results.json
```

**Connection options:**
```bash
python pgvector_bench.py \
  --host myhost \
  --port 5432 \
  --database mydb \
  --user myuser \
  --password mypass \
  --table vectors
```

### 2. visualize.py

Generate interactive HTML reports from benchmark results.

**Usage:**
```bash
python visualize.py results.json --output report.html
```

The report includes:
- Recall vs. QPS scatter plot (Pareto frontier)
- Build time comparison
- Latency distribution (P50, P99)
- Parameter sensitivity analysis
- Index size comparison

### 3. generate_dataset.py

Create synthetic benchmark datasets.

**Preset datasets:**
```bash
# Small: 10k vectors, 128 dimensions
python generate_dataset.py --preset sift-small

# Medium: 100k vectors, 100 dimensions
python generate_dataset.py --preset glove-medium

# Large: 1M vectors, 1536 dimensions
python generate_dataset.py --preset openai-large
```

**Custom datasets:**
```bash
python generate_dataset.py \
  --name my_dataset \
  --count 50000 \
  --dimensions 768 \
  --distribution normalized \
  --drop
```

## Benchmark Scenarios

Pre-configured benchmark scenarios are available in the `scenarios/` directory:

### HNSW Parameter Sweep

Tests different HNSW parameter combinations:

```bash
python pgvector_bench.py \
  --scenario scenarios/hnsw_sweep.yaml \
  --table my_vectors \
  --output hnsw_sweep.json
```

**Tests:**
- m: [8, 16, 32, 64]
- ef_construction: [64]
- ef_search: [40, 100, 200, 400]

### IVFFlat Parameter Sweep

Tests different IVFFlat parameter combinations:

```bash
python pgvector_bench.py \
  --scenario scenarios/ivfflat_sweep.yaml \
  --table my_vectors \
  --output ivfflat_sweep.json
```

**Tests:**
- lists: [100, 1000, 5000]
- probes: [1, 10, 50, 100]

### HNSW vs IVFFlat Comparison

Direct comparison between index types:

```bash
python pgvector_bench.py \
  --scenario scenarios/comparison.yaml \
  --table my_vectors \
  --output comparison.json
```

### HNSW ef_search Tuning

Fine-tune ef_search without rebuilding the index:

```bash
python pgvector_bench.py \
  --scenario scenarios/hnsw_ef_search_sweep.yaml \
  --table my_vectors \
  --output ef_search_tuning.json
```

## Understanding Results

### Metrics Explained

- **recall@k**: Percentage of true nearest neighbors found (0-1, higher is better)
- **QPS**: Queries per second (higher is better)
- **p50_latency_ms**: Median query latency in milliseconds (lower is better)
- **p99_latency_ms**: 99th percentile latency (lower is better)
- **build_time_s**: Index build time in seconds
- **index_size_mb**: Index size in megabytes

### Example Output

```json
{
  "metadata": {
    "pgvector_version": "0.8.1",
    "dataset": {
      "table": "sift_10k",
      "rows": 10000,
      "dimensions": 128
    }
  },
  "results": [
    {
      "scenario": "HNSW Parameter Sweep",
      "index_type": "hnsw",
      "parameters": {
        "m": 16,
        "ef_construction": 64,
        "ef_search": 40
      },
      "metrics": {
        "recall@10": 0.952,
        "qps": 1250.3,
        "p50_latency_ms": 0.78,
        "p99_latency_ms": 1.92,
        "build_time_s": 15.2,
        "index_size_mb": 24.5
      }
    }
  ]
}
```

## Complete Workflow Example

### Scenario: Tuning HNSW for Production

**Step 1: Generate test dataset**
```bash
python generate_dataset.py \
  --name products \
  --count 100000 \
  --dimensions 1536 \
  --distribution normalized
```

**Step 2: Run parameter sweep**
```bash
python pgvector_bench.py \
  --table products \
  --scenario scenarios/hnsw_sweep.yaml \
  --queries 200 \
  --output products_sweep.json
```

**Step 3: Generate visualization**
```bash
python visualize.py products_sweep.json --output products_report.html
```

**Step 4: Analyze results**

Open `products_report.html` in a browser and look for:

1. **Recall-QPS Frontier**: Find the best balance for your use case
   - High recall (>95%) + moderate QPS: Use higher ef_search (100-200)
   - Moderate recall (~90%) + high QPS: Use lower ef_search (40-64)

2. **Build Time**: Consider if slower builds are acceptable
   - Larger m values give better recall but slower builds
   - For read-heavy workloads, higher build time is usually worth it

3. **Index Size**: Ensure it fits in your available RAM
   - Larger m values create larger indexes
   - Balance between memory usage and performance

**Step 5: Apply optimal parameters**

Based on results, apply the best configuration:

```sql
-- Example: Choosing m=16, ef_search=100 for 95%+ recall
CREATE INDEX products_embedding_idx ON products
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);

SET hnsw.ef_search = 100;
```

**Step 6: Validate in production**

Run a targeted benchmark with your chosen parameters:

```bash
python pgvector_bench.py \
  --table products \
  --index hnsw \
  --m 16 \
  --ef-construction 64 \
  --ef-search 100 \
  --queries 1000 \
  --output production_validation.json
```

## Parameter Guidelines

### HNSW Parameters

**m (max connections per layer)**
- **Default:** 16
- **Range:** 8-64
- **Trade-offs:**
  - Higher → Better recall, slower build, larger index
  - Lower → Faster build, smaller index, lower recall
- **Recommendations:**
  - Small datasets (<100k): m=8 or m=16
  - Large datasets (>1M): m=16 or m=32
  - High recall requirements: m=32 or m=64

**ef_construction (build quality)**
- **Default:** 64
- **Range:** 64-400
- **Trade-offs:**
  - Higher → Better recall, much slower build
  - Lower → Faster build, lower recall
- **Recommendations:**
  - Development/testing: 64
  - Production: 64-128
  - Critical accuracy: 200+

**ef_search (query quality)**
- **Default:** 40
- **Range:** 10-400
- **Trade-offs:**
  - Higher → Better recall, slower queries
  - Lower → Faster queries, lower recall
- **Recommendations:**
  - Fast approximate search: 10-40
  - Balanced: 40-100
  - High accuracy: 100-400

### IVFFlat Parameters

**lists (number of clusters)**
- **Default:** Based on dataset size
- **Rule of thumb:** `lists = rows / 1000`
- **Range:** 100-10000
- **Trade-offs:**
  - More lists → Better recall (up to a point), slower queries
  - Fewer lists → Faster queries, lower recall
- **Recommendations:**
  - <100k rows: 100-1000 lists
  - 100k-1M rows: 1000-5000 lists
  - >1M rows: 5000+ lists

**probes (lists searched per query)**
- **Default:** 1
- **Range:** 1-lists
- **Trade-offs:**
  - More probes → Better recall, slower queries
  - Fewer probes → Faster queries, lower recall
- **Recommendations:**
  - Fast approximate: 1-10 probes
  - Balanced: 10-50 probes
  - High accuracy: 50+ probes (but consider HNSW instead)

## Best Practices

### 1. Start with Reference Datasets

Before benchmarking production data, validate your setup:

```bash
# Quick validation (30 seconds)
python generate_dataset.py --preset sift-small
python pgvector_bench.py --table sift_10k --output validation.json
```

### 2. Use Representative Query Sets

- Use at least 100 queries for stable results
- Sample queries from real usage patterns
- Consider temporal distribution (if relevant)

### 3. Measure What Matters

Different use cases have different priorities:

| Use Case | Priority Metrics |
|----------|------------------|
| Real-time search | p99 latency, QPS |
| Batch processing | recall, build time |
| Memory-constrained | index size, recall |
| Hybrid (most common) | recall, p50 latency, QPS |

### 4. Benchmark in Stages

1. **Quick sweep** (small dataset, broad parameters)
2. **Focused tuning** (medium dataset, narrow parameters)
3. **Production validation** (full dataset, final parameters)

### 5. Document Your Results

Keep a benchmark log:

```bash
# Create a results directory
mkdir benchmark_results

# Name results with date and config
python pgvector_bench.py ... --output results_$(date +%Y%m%d)_hnsw_m16.json

# Store reports together
python visualize.py results_*.json --output report_$(date +%Y%m%d).html
```

## Custom Scenarios

Create your own scenario files for repeated benchmarks:

**my_scenario.yaml:**
```yaml
name: "My Custom Benchmark"
index_type: hnsw

parameters:
  m: [16, 32]
  ef_construction: [64, 128]
  ef_search: [40, 64, 100]

metrics:
  - recall
  - qps
  - latency
```

**Run it:**
```bash
python pgvector_bench.py --scenario my_scenario.yaml --table my_data --output results.json
```

## Troubleshooting

### Benchmark is too slow

- Start with smaller datasets (10k-100k vectors)
- Reduce `--queries` parameter (default 100)
- Use fewer parameter combinations
- Skip exact search computation (coming in future versions)

### Out of memory errors

- Reduce dataset size
- Decrease HNSW m parameter
- Decrease IVFFlat lists parameter
- Increase PostgreSQL shared_buffers

### Poor recall results

- Check vector normalization (for cosine similarity)
- Verify correct distance metric
- Increase ef_search or probes
- Try larger m values for HNSW

### Inconsistent results

- Ensure stable database state (no concurrent writes)
- Increase query count for more stable averages
- Check for system resource contention
- Run benchmarks during off-peak hours

## Performance Expectations

Typical results on modern hardware (8-core CPU, 64GB RAM, SSD storage):

### HNSW (m=16, ef_construction=64)

| Dataset Size | Dimensions | Build Time | Recall@10 | QPS (ef_search=40) |
|--------------|------------|------------|-----------|-------------------|
| 10k | 128 | 15s | 95%+ | 2000+ |
| 100k | 384 | 5min | 95%+ | 1500+ |
| 1M | 768 | 45min | 95%+ | 1000+ |
| 1M | 1536 | 90min | 95%+ | 800+ |

### IVFFlat (lists=1000, probes=10)

| Dataset Size | Dimensions | Build Time | Recall@10 | QPS |
|--------------|------------|------------|-----------|-----|
| 10k | 128 | 5s | 85-90% | 500+ |
| 100k | 384 | 1min | 85-90% | 400+ |
| 1M | 768 | 10min | 85-90% | 300+ |
| 1M | 1536 | 20min | 85-90% | 200+ |

*Note: Results vary significantly based on hardware, data distribution, and PostgreSQL configuration*

## Contributing

Contributions are welcome! Areas for improvement:

- Additional benchmark scenarios
- Support for filtering benchmarks
- Multi-threaded query performance testing
- Memory usage profiling
- Integration with CI/CD
- Additional visualization types

## References

- [pgvector GitHub](https://github.com/pgvector/pgvector)
- [HNSW paper](https://arxiv.org/abs/1603.09320)
- [ANN Benchmarks](http://ann-benchmarks.com/)
- [Faiss Benchmarks](https://github.com/facebookresearch/faiss/wiki/Comparing-indexes)

## License

This benchmarking suite is part of pgvector and follows the same license (PostgreSQL License).

---

**Questions or Issues?** Please open an issue on the [pgvector GitHub repository](https://github.com/pgvector/pgvector/issues).
