#!/usr/bin/env python3
"""
pgvector Benchmarking Suite

Measures index performance (recall, QPS, build time) for pgvector indexes.
Supports HNSW and IVFFlat indexes with configurable parameters.
"""

import argparse
import json
import time
import sys
import platform
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
import statistics

try:
    import psycopg2
    from psycopg2.extras import execute_values
except ImportError:
    print("Error: psycopg2 not installed. Run: pip install psycopg2-binary", file=sys.stderr)
    sys.exit(1)

try:
    import numpy as np
except ImportError:
    print("Error: numpy not installed. Run: pip install numpy", file=sys.stderr)
    sys.exit(1)

try:
    import yaml
except ImportError:
    print("Warning: PyYAML not installed. Scenario files won't work. Run: pip install pyyaml", file=sys.stderr)
    yaml = None


class BenchmarkConfig:
    """Configuration for a single benchmark run"""
    def __init__(
        self,
        host: str = "localhost",
        port: int = 5432,
        database: str = "postgres",
        user: str = "postgres",
        password: Optional[str] = None,
        table: str = "items",
        column: str = "embedding",
        id_column: str = "id",
        num_queries: int = 100,
        k: int = 10,
        distance_metric: str = "l2",
        scenario_file: Optional[str] = None,
        output_file: Optional[str] = None
    ):
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.table = table
        self.column = column
        self.id_column = id_column
        self.num_queries = num_queries
        self.k = k
        self.distance_metric = distance_metric
        self.scenario_file = scenario_file
        self.output_file = output_file


class PgVectorBenchmark:
    """Main benchmarking class"""

    def __init__(self, config: BenchmarkConfig):
        self.config = config
        self.conn = None
        self.dimension = None
        self.total_rows = 0

        # Distance operators
        self.distance_ops = {
            'l2': '<->',
            'inner_product': '<#>',
            'cosine': '<=>'
        }

        # Index operators
        self.index_ops = {
            'l2': 'vector_l2_ops',
            'inner_product': 'vector_ip_ops',
            'cosine': 'vector_cosine_ops'
        }

    def connect(self):
        """Establish database connection"""
        try:
            self.conn = psycopg2.connect(
                host=self.config.host,
                port=self.config.port,
                database=self.config.database,
                user=self.config.user,
                password=self.config.password
            )
            self.conn.autocommit = False
            print(f"Connected to {self.config.database} at {self.config.host}:{self.config.port}")
        except Exception as e:
            print(f"Error connecting to database: {e}", file=sys.stderr)
            sys.exit(1)

    def get_metadata(self) -> Dict[str, Any]:
        """Collect system and dataset metadata"""
        cursor = self.conn.cursor()

        # Get PostgreSQL version
        cursor.execute("SELECT version();")
        pg_version = cursor.fetchone()[0]

        # Get pgvector version
        cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector';")
        result = cursor.fetchone()
        pgvector_version = result[0] if result else "unknown"

        # Get dataset info
        cursor.execute(f"SELECT COUNT(*) FROM {self.config.table};")
        self.total_rows = cursor.fetchone()[0]

        # Get vector dimension
        cursor.execute(
            f"SELECT {self.config.column} FROM {self.config.table} LIMIT 1;"
        )
        sample_vector = cursor.fetchone()[0]
        self.dimension = len(sample_vector) if sample_vector else 0

        # Get vector type
        cursor.execute(f"""
            SELECT data_type
            FROM information_schema.columns
            WHERE table_name = '{self.config.table}'
            AND column_name = '{self.config.column}';
        """)
        vector_type = cursor.fetchone()[0]

        cursor.close()

        return {
            "pgvector_version": pgvector_version,
            "postgres_version": pg_version,
            "dataset": {
                "table": self.config.table,
                "rows": self.total_rows,
                "dimensions": self.dimension,
                "vector_type": vector_type
            },
            "hardware": {
                "platform": platform.system(),
                "processor": platform.processor() or platform.machine(),
                "python_version": platform.python_version()
            },
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def get_query_vectors(self) -> List[List[float]]:
        """Sample random vectors from the table for queries"""
        cursor = self.conn.cursor()
        cursor.execute(f"""
            SELECT {self.config.column}
            FROM {self.config.table}
            ORDER BY random()
            LIMIT {self.config.num_queries};
        """)
        query_vectors = [row[0] for row in cursor.fetchall()]
        cursor.close()
        return query_vectors

    def compute_exact_results(
        self,
        query_vectors: List[List[float]]
    ) -> List[List[Any]]:
        """Compute exact k-NN results (ground truth)"""
        print(f"Computing exact results for {len(query_vectors)} queries (this may take a while)...")

        cursor = self.conn.cursor()
        exact_results = []
        distance_op = self.distance_ops[self.config.distance_metric]

        for i, query_vec in enumerate(query_vectors):
            if (i + 1) % 10 == 0:
                print(f"  Progress: {i + 1}/{len(query_vectors)}")

            # Format vector for SQL
            vec_str = '[' + ','.join(map(str, query_vec)) + ']'

            cursor.execute(f"""
                SELECT {self.config.id_column}
                FROM {self.config.table}
                ORDER BY {self.config.column} {distance_op} '{vec_str}'
                LIMIT {self.config.k};
            """)

            result_ids = [row[0] for row in cursor.fetchall()]
            exact_results.append(result_ids)

        cursor.close()
        print("Exact results computed.")
        return exact_results

    def build_index(
        self,
        index_type: str,
        parameters: Dict[str, Any]
    ) -> float:
        """Build an index and return build time in seconds"""
        cursor = self.conn.cursor()
        index_name = f"bench_{index_type}_idx"

        # Drop existing index if present
        cursor.execute(f"DROP INDEX IF EXISTS {index_name};")
        self.conn.commit()

        # Build index
        print(f"Building {index_type.upper()} index with params {parameters}...")

        distance_ops_name = self.index_ops[self.config.distance_metric]

        if index_type == "hnsw":
            m = parameters.get('m', 16)
            ef_construction = parameters.get('ef_construction', 64)

            create_sql = f"""
                CREATE INDEX {index_name} ON {self.config.table}
                USING hnsw ({self.config.column} {distance_ops_name})
                WITH (m = {m}, ef_construction = {ef_construction});
            """
        elif index_type == "ivfflat":
            lists = parameters.get('lists', 100)

            create_sql = f"""
                CREATE INDEX {index_name} ON {self.config.table}
                USING ivfflat ({self.config.column} {distance_ops_name})
                WITH (lists = {lists});
            """
        else:
            raise ValueError(f"Unknown index type: {index_type}")

        start_time = time.time()
        cursor.execute(create_sql)
        self.conn.commit()
        build_time = time.time() - start_time

        print(f"Index built in {build_time:.2f} seconds")

        # Get index size
        cursor.execute(f"""
            SELECT pg_size_pretty(pg_relation_size('{index_name}')) as size,
                   pg_relation_size('{index_name}') as size_bytes;
        """)
        size_result = cursor.fetchone()
        index_size_mb = size_result[1] / (1024 * 1024) if size_result else 0

        cursor.close()

        return build_time, index_size_mb

    def set_search_params(self, index_type: str, parameters: Dict[str, Any]):
        """Set runtime search parameters"""
        cursor = self.conn.cursor()

        if index_type == "hnsw":
            ef_search = parameters.get('ef_search', 40)
            cursor.execute(f"SET hnsw.ef_search = {ef_search};")
        elif index_type == "ivfflat":
            probes = parameters.get('probes', 1)
            cursor.execute(f"SET ivfflat.probes = {probes};")

        self.conn.commit()
        cursor.close()

    def measure_query_performance(
        self,
        query_vectors: List[List[float]],
        exact_results: List[List[Any]],
        num_threads: int = 1
    ) -> Dict[str, float]:
        """Measure query performance (recall, QPS, latency)"""
        print(f"Measuring query performance with {num_threads} thread(s)...")

        distance_op = self.distance_ops[self.config.distance_metric]

        # Single-threaded for latency measurement
        latencies = []
        recalls = []

        cursor = self.conn.cursor()

        for i, query_vec in enumerate(query_vectors):
            vec_str = '[' + ','.join(map(str, query_vec)) + ']'

            start = time.perf_counter()
            cursor.execute(f"""
                SELECT {self.config.id_column}
                FROM {self.config.table}
                ORDER BY {self.config.column} {distance_op} '{vec_str}'
                LIMIT {self.config.k};
            """)
            result_ids = [row[0] for row in cursor.fetchall()]
            latency = (time.perf_counter() - start) * 1000  # Convert to ms

            latencies.append(latency)

            # Compute recall
            exact_set = set(exact_results[i])
            approx_set = set(result_ids)
            recall = len(exact_set & approx_set) / len(exact_set)
            recalls.append(recall)

        cursor.close()

        # Compute metrics
        avg_recall = statistics.mean(recalls)
        avg_latency = statistics.mean(latencies)
        p50_latency = statistics.median(latencies)
        p99_latency = sorted(latencies)[int(len(latencies) * 0.99)]
        qps = 1000.0 / avg_latency  # queries per second

        print(f"  Recall@{self.config.k}: {avg_recall:.4f}")
        print(f"  QPS: {qps:.2f}")
        print(f"  P50 latency: {p50_latency:.2f}ms")
        print(f"  P99 latency: {p99_latency:.2f}ms")

        return {
            f"recall@{self.config.k}": avg_recall,
            "qps": qps,
            "avg_latency_ms": avg_latency,
            "p50_latency_ms": p50_latency,
            "p99_latency_ms": p99_latency
        }

    def run_benchmark(
        self,
        index_type: str,
        build_params: Dict[str, Any],
        search_params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Run a complete benchmark for a single configuration"""
        if search_params is None:
            search_params = build_params

        # Get query vectors
        query_vectors = self.get_query_vectors()

        # Compute exact results
        exact_results = self.compute_exact_results(query_vectors)

        # Build index
        build_time, index_size_mb = self.build_index(index_type, build_params)

        # Set search parameters
        self.set_search_params(index_type, search_params)

        # Measure performance
        perf_metrics = self.measure_query_performance(query_vectors, exact_results)

        # Combine all metrics
        result = {
            "index_type": index_type,
            "parameters": {**build_params, **search_params},
            "metrics": {
                **perf_metrics,
                "build_time_s": build_time,
                "index_size_mb": index_size_mb
            }
        }

        return result

    def run_scenario(self, scenario: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Run a benchmark scenario with multiple configurations"""
        scenario_name = scenario.get("name", "unnamed")
        print(f"\n{'='*60}")
        print(f"Running scenario: {scenario_name}")
        print(f"{'='*60}\n")

        results = []

        # Handle comparison scenarios
        if "compare" in scenario:
            for config in scenario["compare"]:
                index_type = config["index"]
                params = config["params"]

                result = self.run_benchmark(index_type, params)
                result["scenario"] = scenario_name
                results.append(result)

        # Handle parameter sweep scenarios
        else:
            index_type = scenario.get("index_type")
            parameters = scenario.get("parameters", {})

            # Generate all parameter combinations
            param_combinations = self._generate_param_combinations(parameters)

            for params in param_combinations:
                result = self.run_benchmark(index_type, params)
                result["scenario"] = scenario_name
                results.append(result)

        return results

    def _generate_param_combinations(
        self,
        parameters: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Generate all combinations of parameters"""
        # Simple implementation - for each parameter, if it's a list, try all values
        # Otherwise use the single value

        keys = list(parameters.keys())
        if not keys:
            return [{}]

        def recurse(index):
            if index >= len(keys):
                return [{}]

            key = keys[index]
            value = parameters[key]
            rest = recurse(index + 1)

            if isinstance(value, list):
                result = []
                for v in value:
                    for r in rest:
                        result.append({key: v, **r})
                return result
            else:
                return [{key: value, **r} for r in rest]

        return recurse(0)

    def load_scenario_file(self, filename: str) -> Dict[str, Any]:
        """Load a scenario from a YAML file"""
        if yaml is None:
            raise RuntimeError("PyYAML not installed. Cannot load scenario files.")

        with open(filename, 'r') as f:
            return yaml.safe_load(f)

    def save_results(self, results: List[Dict[str, Any]], metadata: Dict[str, Any]):
        """Save results to JSON file"""
        output = {
            "metadata": metadata,
            "results": results
        }

        if self.config.output_file:
            with open(self.config.output_file, 'w') as f:
                json.dump(output, f, indent=2)
            print(f"\nResults saved to {self.config.output_file}")
        else:
            print(json.dumps(output, indent=2))

    def cleanup(self):
        """Clean up resources"""
        if self.conn:
            self.conn.close()


def main():
    parser = argparse.ArgumentParser(
        description="pgvector Benchmarking Suite",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Simple benchmark with default HNSW parameters
  python pgvector_bench.py --table items --column embedding --output results.json

  # Run a scenario file
  python pgvector_bench.py --scenario scenarios/hnsw_sweep.yaml --output hnsw_results.json

  # Custom database connection
  python pgvector_bench.py --host myhost --database mydb --user myuser --table vectors
        """
    )

    # Connection parameters
    parser.add_argument("--host", default="localhost", help="Database host")
    parser.add_argument("--port", type=int, default=5432, help="Database port")
    parser.add_argument("--database", default="postgres", help="Database name")
    parser.add_argument("--user", default="postgres", help="Database user")
    parser.add_argument("--password", help="Database password")

    # Table parameters
    parser.add_argument("--table", default="items", help="Table name")
    parser.add_argument("--column", default="embedding", help="Vector column name")
    parser.add_argument("--id-column", default="id", help="ID column name")

    # Benchmark parameters
    parser.add_argument("--queries", type=int, default=100, help="Number of test queries")
    parser.add_argument("--k", type=int, default=10, help="Number of nearest neighbors (k)")
    parser.add_argument("--distance", default="l2",
                       choices=["l2", "cosine", "inner_product"],
                       help="Distance metric")

    # Scenario and output
    parser.add_argument("--scenario", help="YAML scenario file to run")
    parser.add_argument("--output", help="Output JSON file")

    # Index parameters (for simple single-run mode)
    parser.add_argument("--index", choices=["hnsw", "ivfflat"], help="Index type")
    parser.add_argument("--m", type=int, help="HNSW m parameter")
    parser.add_argument("--ef-construction", type=int, help="HNSW ef_construction")
    parser.add_argument("--ef-search", type=int, help="HNSW ef_search")
    parser.add_argument("--lists", type=int, help="IVFFlat lists parameter")
    parser.add_argument("--probes", type=int, help="IVFFlat probes parameter")

    args = parser.parse_args()

    # Create config
    config = BenchmarkConfig(
        host=args.host,
        port=args.port,
        database=args.database,
        user=args.user,
        password=args.password,
        table=args.table,
        column=args.column,
        id_column=args.id_column,
        num_queries=args.queries,
        k=args.k,
        distance_metric=args.distance,
        scenario_file=args.scenario,
        output_file=args.output
    )

    # Create benchmark instance
    bench = PgVectorBenchmark(config)
    bench.connect()

    # Get metadata
    metadata = bench.get_metadata()

    results = []

    try:
        # Run scenario file or simple benchmark
        if args.scenario:
            scenario = bench.load_scenario_file(args.scenario)
            results = bench.run_scenario(scenario)
        elif args.index:
            # Simple single benchmark
            params = {}
            if args.index == "hnsw":
                if args.m:
                    params['m'] = args.m
                if args.ef_construction:
                    params['ef_construction'] = args.ef_construction
                if args.ef_search:
                    params['ef_search'] = args.ef_search
            elif args.index == "ivfflat":
                if args.lists:
                    params['lists'] = args.lists
                if args.probes:
                    params['probes'] = args.probes

            result = bench.run_benchmark(args.index, params)
            result["scenario"] = "single_run"
            results.append(result)
        else:
            # Default: run a simple HNSW benchmark
            print("No scenario or index specified. Running default HNSW benchmark...")
            result = bench.run_benchmark("hnsw", {"m": 16, "ef_construction": 64, "ef_search": 40})
            result["scenario"] = "default"
            results.append(result)

        # Save results
        bench.save_results(results, metadata)

    finally:
        bench.cleanup()


if __name__ == "__main__":
    main()
