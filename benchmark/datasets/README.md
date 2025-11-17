# pgvector Benchmark Datasets

This directory contains reference datasets for benchmarking pgvector indexes. These datasets allow you to reproduce published benchmark results and compare performance across different hardware configurations.

## Available Datasets

### Synthetic Datasets

You can generate synthetic datasets using the `generate_dataset.py` script:

```bash
# Generate a small SIFT-like dataset (10k vectors, 128 dimensions)
python ../generate_dataset.py --preset sift-small

# Generate a medium GloVe-like dataset (100k vectors, 100 dimensions)
python ../generate_dataset.py --preset glove-medium

# Generate a large OpenAI ada-002-like dataset (1M vectors, 1536 dimensions)
python ../generate_dataset.py --preset openai-large
```

### Dataset Characteristics

#### SIFT-10k
- **Vectors:** 10,000
- **Dimensions:** 128
- **Distribution:** Normalized (unit vectors)
- **Use case:** Small-scale testing, quick parameter tuning
- **Typical use:** Image feature descriptors

#### GloVe-100k
- **Vectors:** 100,000
- **Dimensions:** 100
- **Distribution:** Normal
- **Use case:** Medium-scale semantic search
- **Typical use:** Word embeddings, text similarity

#### OpenAI-1M
- **Vectors:** 1,000,000
- **Dimensions:** 1536
- **Distribution:** Normalized (unit vectors)
- **Use case:** Large-scale production testing
- **Typical use:** Document embeddings, semantic search at scale

## Using Real Datasets

For production benchmarking, we recommend using your own data. However, you can also use publicly available datasets:

### SIFT (Real)
- **Source:** [ANN Benchmarks](http://corpus-texmex.irisa.fr/)
- **Vectors:** 1M base vectors, 10k query vectors
- **Dimensions:** 128
- **License:** Free for research

### GloVe (Real)
- **Source:** [Stanford NLP](https://nlp.stanford.edu/projects/glove/)
- **Vectors:** Various sizes (42B, 840B tokens)
- **Dimensions:** 50, 100, 200, 300
- **License:** Public Domain

### Deep1B (Real)
- **Source:** [Yandex Research](https://research.yandex.com/datasets/biganns)
- **Vectors:** 1 billion vectors
- **Dimensions:** 96
- **License:** Free for research
- **Note:** Very large, requires significant storage

## Benchmark Methodology

### Recommended Workflow

1. **Start Small:** Test with SIFT-10k to validate your setup
2. **Scale Up:** Move to GloVe-100k for realistic parameter tuning
3. **Production Scale:** Use OpenAI-1M or your own data for final validation

### Example Benchmark

```bash
# 1. Generate test dataset
python generate_dataset.py --preset sift-small

# 2. Run benchmark sweep
python pgvector_bench.py \
  --table sift_10k \
  --scenario scenarios/hnsw_sweep.yaml \
  --output sift_results.json

# 3. Visualize results
python visualize.py sift_results.json --output sift_report.html
```

## Custom Datasets

### Creating Custom Datasets

You can create custom datasets with specific properties:

```bash
# Custom dataset: 50k vectors, 768 dimensions, normalized
python generate_dataset.py \
  --name custom_dataset \
  --count 50000 \
  --dimensions 768 \
  --distribution normalized \
  --drop
```

### Distribution Types

- **normal**: Standard normal distribution (mean=0, std=1)
  - Use for: Word embeddings, general-purpose text

- **uniform**: Uniform distribution [0, 1]
  - Use for: Feature vectors with bounded ranges

- **normalized**: Unit vectors (L2 norm = 1)
  - Use for: Cosine similarity, OpenAI embeddings

## Dataset Storage

For convenience, pre-generated datasets can be exported to SQL format:

```bash
# Export dataset to SQL
pg_dump -t sift_10k --data-only --column-inserts > sift_10k.sql

# Compress for distribution
gzip sift_10k.sql

# Import on another system
gunzip -c sift_10k.sql.gz | psql mydb
```

## Performance Expectations

Approximate benchmark times on typical hardware (8-core CPU, 64GB RAM):

| Dataset | Exact Search | HNSW Build | HNSW Query @10 | IVFFlat Build | IVFFlat Query @10 |
|---------|--------------|------------|----------------|---------------|-------------------|
| SIFT-10k | 30s | 15s | <1ms | 5s | 2ms |
| GloVe-100k | 10min | 5min | 1ms | 1min | 5ms |
| OpenAI-1M | 2-3 hours | 30-45min | 2ms | 10min | 10ms |

*Note: Times are approximate and vary based on hardware and parameters*

## License Considerations

When distributing benchmark datasets:

1. **Synthetic data**: No restrictions (you own it)
2. **Real datasets**: Check original license
3. **Derived datasets**: May inherit original restrictions

For commercial use, prefer synthetic datasets or datasets with permissive licenses (MIT, Apache, CC0).

## Contributing Datasets

If you have interesting benchmark datasets to share:

1. Ensure proper licensing
2. Document dataset characteristics
3. Provide baseline benchmark results
4. Submit a pull request

## References

- [ANN Benchmarks](http://ann-benchmarks.com/) - Cross-library ANN benchmarking
- [Faiss Wiki](https://github.com/facebookresearch/faiss/wiki) - Facebook's benchmarking methodology
- [Vector DB Benchmarks](https://benchmark.vectorview.ai/) - Cloud vector database comparisons
