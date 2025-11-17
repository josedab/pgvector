#!/usr/bin/env python3
"""
Generate synthetic benchmark datasets for pgvector

Creates random vector datasets for testing and benchmarking.
Supports various dataset sizes and dimensions.
"""

import argparse
import sys
from typing import Optional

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


class DatasetGenerator:
    """Generate synthetic vector datasets"""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 5432,
        database: str = "postgres",
        user: str = "postgres",
        password: Optional[str] = None
    ):
        self.host = host
        self.port = port
        self.database = database
        self.user = user
        self.password = password
        self.conn = None

    def connect(self):
        """Establish database connection"""
        try:
            self.conn = psycopg2.connect(
                host=self.host,
                port=self.port,
                database=self.database,
                user=self.user,
                password=self.password
            )
            self.conn.autocommit = False
            print(f"Connected to {self.database} at {self.host}:{self.port}")
        except Exception as e:
            print(f"Error connecting to database: {e}", file=sys.stderr)
            sys.exit(1)

    def create_table(self, table_name: str, dimensions: int, drop_existing: bool = False):
        """Create table for vector data"""
        cursor = self.conn.cursor()

        if drop_existing:
            print(f"Dropping existing table {table_name}...")
            cursor.execute(f"DROP TABLE IF EXISTS {table_name};")

        print(f"Creating table {table_name}...")
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {table_name} (
                id SERIAL PRIMARY KEY,
                embedding vector({dimensions}),
                metadata jsonb
            );
        """)

        self.conn.commit()
        cursor.close()

    def generate_random_vectors(
        self,
        num_vectors: int,
        dimensions: int,
        distribution: str = "normal"
    ) -> np.ndarray:
        """Generate random vectors"""
        print(f"Generating {num_vectors:,} random {dimensions}D vectors ({distribution} distribution)...")

        if distribution == "normal":
            # Standard normal distribution
            vectors = np.random.randn(num_vectors, dimensions).astype(np.float32)
        elif distribution == "uniform":
            # Uniform distribution [0, 1]
            vectors = np.random.rand(num_vectors, dimensions).astype(np.float32)
        elif distribution == "normalized":
            # Unit vectors (normalized)
            vectors = np.random.randn(num_vectors, dimensions).astype(np.float32)
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            vectors = vectors / norms
        else:
            raise ValueError(f"Unknown distribution: {distribution}")

        return vectors

    def insert_vectors(
        self,
        table_name: str,
        vectors: np.ndarray,
        batch_size: int = 1000
    ):
        """Insert vectors into database in batches"""
        cursor = self.conn.cursor()
        num_vectors = len(vectors)

        print(f"Inserting {num_vectors:,} vectors in batches of {batch_size}...")

        for i in range(0, num_vectors, batch_size):
            batch = vectors[i:i + batch_size]
            values = [
                (batch[j].tolist(), {"batch": i // batch_size})
                for j in range(len(batch))
            ]

            execute_values(
                cursor,
                f"INSERT INTO {table_name} (embedding, metadata) VALUES %s",
                values,
                template="(%s::vector, %s::jsonb)"
            )

            if (i + batch_size) % 10000 == 0 or (i + batch_size) >= num_vectors:
                print(f"  Progress: {min(i + batch_size, num_vectors):,} / {num_vectors:,}")

            # Commit every 10 batches
            if (i // batch_size) % 10 == 0:
                self.conn.commit()

        self.conn.commit()
        cursor.close()
        print("Vectors inserted successfully!")

    def create_benchmark_dataset(
        self,
        name: str,
        num_vectors: int,
        dimensions: int,
        distribution: str = "normal",
        drop_existing: bool = False
    ):
        """Create a complete benchmark dataset"""
        print(f"\n{'='*60}")
        print(f"Creating benchmark dataset: {name}")
        print(f"Vectors: {num_vectors:,}, Dimensions: {dimensions}, Distribution: {distribution}")
        print(f"{'='*60}\n")

        # Create table
        self.create_table(name, dimensions, drop_existing)

        # Generate vectors
        vectors = self.generate_random_vectors(num_vectors, dimensions, distribution)

        # Insert vectors
        self.insert_vectors(name, vectors)

        # Create basic statistics
        cursor = self.conn.cursor()
        cursor.execute(f"SELECT COUNT(*) FROM {name};")
        count = cursor.fetchone()[0]
        print(f"\nDataset created successfully!")
        print(f"Table: {name}")
        print(f"Total rows: {count:,}")
        cursor.close()

    def cleanup(self):
        """Clean up resources"""
        if self.conn:
            self.conn.close()


def main():
    parser = argparse.ArgumentParser(
        description="Generate synthetic vector datasets for pgvector benchmarking",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Preset datasets:
  sift-small    : 10k vectors, 128 dimensions (SIFT-like)
  glove-medium  : 100k vectors, 100 dimensions (GloVe-like)
  openai-large  : 1M vectors, 1536 dimensions (OpenAI ada-002-like)

Examples:
  # Create a small test dataset
  python generate_dataset.py --name test_vectors --count 1000 --dimensions 128

  # Create a preset dataset
  python generate_dataset.py --preset sift-small

  # Create a large dataset with custom distribution
  python generate_dataset.py --name large_dataset --count 1000000 --dimensions 768 --distribution normalized
        """
    )

    # Connection parameters
    parser.add_argument("--host", default="localhost", help="Database host")
    parser.add_argument("--port", type=int, default=5432, help="Database port")
    parser.add_argument("--database", default="postgres", help="Database name")
    parser.add_argument("--user", default="postgres", help="Database user")
    parser.add_argument("--password", help="Database password")

    # Dataset parameters
    parser.add_argument("--name", help="Table name for the dataset")
    parser.add_argument("--count", type=int, help="Number of vectors")
    parser.add_argument("--dimensions", type=int, help="Vector dimensions")
    parser.add_argument("--distribution", default="normal",
                       choices=["normal", "uniform", "normalized"],
                       help="Distribution type")
    parser.add_argument("--drop", action="store_true",
                       help="Drop existing table if it exists")

    # Presets
    parser.add_argument("--preset", choices=["sift-small", "glove-medium", "openai-large"],
                       help="Use a preset dataset configuration")

    args = parser.parse_args()

    # Handle presets
    if args.preset:
        if args.preset == "sift-small":
            args.name = "sift_10k"
            args.count = 10000
            args.dimensions = 128
            args.distribution = "normalized"
        elif args.preset == "glove-medium":
            args.name = "glove_100k"
            args.count = 100000
            args.dimensions = 100
            args.distribution = "normal"
        elif args.preset == "openai-large":
            args.name = "openai_1m"
            args.count = 1000000
            args.dimensions = 1536
            args.distribution = "normalized"

    # Validate parameters
    if not args.name or not args.count or not args.dimensions:
        parser.error("Either --preset or all of --name, --count, --dimensions are required")

    # Create generator
    generator = DatasetGenerator(
        host=args.host,
        port=args.port,
        database=args.database,
        user=args.user,
        password=args.password
    )

    try:
        generator.connect()
        generator.create_benchmark_dataset(
            name=args.name,
            num_vectors=args.count,
            dimensions=args.dimensions,
            distribution=args.distribution,
            drop_existing=args.drop
        )
    finally:
        generator.cleanup()


if __name__ == "__main__":
    main()
