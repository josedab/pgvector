#!/usr/bin/env python3
"""
pgvector Benchmark Visualization

Generates HTML reports with interactive charts from benchmark results.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import List, Dict, Any

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    import plotly.express as px
except ImportError:
    print("Error: plotly not installed. Run: pip install plotly", file=sys.stderr)
    sys.exit(1)


class BenchmarkVisualizer:
    """Generates visualizations from benchmark results"""

    def __init__(self, results_file: str):
        self.results_file = results_file
        self.data = self._load_results()
        self.metadata = self.data.get("metadata", {})
        self.results = self.data.get("results", [])

    def _load_results(self) -> Dict[str, Any]:
        """Load results from JSON file"""
        try:
            with open(self.results_file, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading results file: {e}", file=sys.stderr)
            sys.exit(1)

    def create_recall_vs_qps_plot(self) -> go.Figure:
        """Create recall vs QPS scatter plot (Pareto frontier)"""
        # Group by index type
        hnsw_results = [r for r in self.results if r.get("index_type") == "hnsw"]
        ivfflat_results = [r for r in self.results if r.get("index_type") == "ivfflat"]

        fig = go.Figure()

        # Plot HNSW results
        if hnsw_results:
            recalls = [r["metrics"].get("recall@10", r["metrics"].get("recall@100", 0)) for r in hnsw_results]
            qps_values = [r["metrics"]["qps"] for r in hnsw_results]
            hover_texts = [
                f"HNSW<br>" +
                f"m={r['parameters'].get('m', 'N/A')}<br>" +
                f"ef_search={r['parameters'].get('ef_search', 'N/A')}<br>" +
                f"QPS: {r['metrics']['qps']:.1f}<br>" +
                f"Recall: {r['metrics'].get('recall@10', r['metrics'].get('recall@100', 0)):.3f}"
                for r in hnsw_results
            ]

            fig.add_trace(go.Scatter(
                x=recalls,
                y=qps_values,
                mode='markers',
                name='HNSW',
                marker=dict(size=10, color='blue'),
                hovertext=hover_texts,
                hoverinfo='text'
            ))

        # Plot IVFFlat results
        if ivfflat_results:
            recalls = [r["metrics"].get("recall@10", r["metrics"].get("recall@100", 0)) for r in ivfflat_results]
            qps_values = [r["metrics"]["qps"] for r in ivfflat_results]
            hover_texts = [
                f"IVFFlat<br>" +
                f"lists={r['parameters'].get('lists', 'N/A')}<br>" +
                f"probes={r['parameters'].get('probes', 'N/A')}<br>" +
                f"QPS: {r['metrics']['qps']:.1f}<br>" +
                f"Recall: {r['metrics'].get('recall@10', r['metrics'].get('recall@100', 0)):.3f}"
                for r in ivfflat_results
            ]

            fig.add_trace(go.Scatter(
                x=recalls,
                y=qps_values,
                mode='markers',
                name='IVFFlat',
                marker=dict(size=10, color='red'),
                hovertext=hover_texts,
                hoverinfo='text'
            ))

        fig.update_layout(
            title="Recall vs. QPS (Pareto Frontier)",
            xaxis_title="Recall",
            yaxis_title="Queries per Second (QPS)",
            hovermode='closest',
            showlegend=True,
            height=500
        )

        return fig

    def create_build_time_comparison(self) -> go.Figure:
        """Create build time comparison bar chart"""
        # Group results by configuration
        configs = []
        build_times = []
        colors = []

        for r in self.results:
            index_type = r.get("index_type")
            params = r.get("parameters", {})

            if index_type == "hnsw":
                label = f"HNSW (m={params.get('m', 'N/A')})"
                color = 'blue'
            elif index_type == "ivfflat":
                label = f"IVFFlat (lists={params.get('lists', 'N/A')})"
                color = 'red'
            else:
                label = index_type
                color = 'gray'

            configs.append(label)
            build_times.append(r["metrics"].get("build_time_s", 0))
            colors.append(color)

        fig = go.Figure(data=[
            go.Bar(
                x=configs,
                y=build_times,
                marker_color=colors,
                text=[f"{t:.1f}s" for t in build_times],
                textposition='auto',
            )
        ])

        fig.update_layout(
            title="Index Build Time Comparison",
            xaxis_title="Configuration",
            yaxis_title="Build Time (seconds)",
            showlegend=False,
            height=400
        )

        return fig

    def create_parameter_sensitivity_plot(self) -> go.Figure:
        """Create parameter sensitivity plot for HNSW ef_search"""
        # Filter for HNSW results with varying ef_search
        hnsw_results = [r for r in self.results if r.get("index_type") == "hnsw"]

        if not hnsw_results:
            # Return empty figure
            fig = go.Figure()
            fig.add_annotation(
                text="No HNSW results available",
                xref="paper", yref="paper",
                x=0.5, y=0.5, showarrow=False
            )
            return fig

        # Group by ef_search value
        ef_search_values = sorted(set(r["parameters"].get("ef_search", 0) for r in hnsw_results))

        if len(ef_search_values) <= 1:
            fig = go.Figure()
            fig.add_annotation(
                text="Insufficient data for sensitivity analysis",
                xref="paper", yref="paper",
                x=0.5, y=0.5, showarrow=False
            )
            return fig

        recalls = []
        qps_values = []
        latencies = []

        for ef_search in ef_search_values:
            matching = [r for r in hnsw_results if r["parameters"].get("ef_search") == ef_search]
            if matching:
                r = matching[0]  # Take first match
                recalls.append(r["metrics"].get("recall@10", r["metrics"].get("recall@100", 0)))
                qps_values.append(r["metrics"]["qps"])
                latencies.append(r["metrics"].get("p50_latency_ms", 0))

        # Create subplot with 3 charts
        fig = make_subplots(
            rows=1, cols=3,
            subplot_titles=("Recall vs ef_search", "QPS vs ef_search", "Latency vs ef_search")
        )

        # Recall
        fig.add_trace(
            go.Scatter(x=ef_search_values, y=recalls, mode='lines+markers', name='Recall'),
            row=1, col=1
        )

        # QPS
        fig.add_trace(
            go.Scatter(x=ef_search_values, y=qps_values, mode='lines+markers', name='QPS'),
            row=1, col=2
        )

        # Latency
        fig.add_trace(
            go.Scatter(x=ef_search_values, y=latencies, mode='lines+markers', name='Latency'),
            row=1, col=3
        )

        fig.update_xaxes(title_text="ef_search", row=1, col=1)
        fig.update_xaxes(title_text="ef_search", row=1, col=2)
        fig.update_xaxes(title_text="ef_search", row=1, col=3)

        fig.update_yaxes(title_text="Recall", row=1, col=1)
        fig.update_yaxes(title_text="QPS", row=1, col=2)
        fig.update_yaxes(title_text="Latency (ms)", row=1, col=3)

        fig.update_layout(
            title_text="HNSW ef_search Parameter Sensitivity",
            showlegend=False,
            height=400
        )

        return fig

    def create_latency_distribution_plot(self) -> go.Figure:
        """Create latency distribution comparison"""
        configs = []
        p50_latencies = []
        p99_latencies = []

        for r in self.results:
            index_type = r.get("index_type")
            params = r.get("parameters", {})

            if index_type == "hnsw":
                label = f"HNSW (ef_search={params.get('ef_search', 'N/A')})"
            elif index_type == "ivfflat":
                label = f"IVFFlat (probes={params.get('probes', 'N/A')})"
            else:
                label = index_type

            configs.append(label)
            p50_latencies.append(r["metrics"].get("p50_latency_ms", 0))
            p99_latencies.append(r["metrics"].get("p99_latency_ms", 0))

        fig = go.Figure(data=[
            go.Bar(name='P50 Latency', x=configs, y=p50_latencies),
            go.Bar(name='P99 Latency', x=configs, y=p99_latencies)
        ])

        fig.update_layout(
            title="Latency Distribution (P50 vs P99)",
            xaxis_title="Configuration",
            yaxis_title="Latency (ms)",
            barmode='group',
            height=400
        )

        return fig

    def create_index_size_comparison(self) -> go.Figure:
        """Create index size comparison"""
        configs = []
        sizes = []
        colors = []

        for r in self.results:
            index_type = r.get("index_type")
            params = r.get("parameters", {})

            if index_type == "hnsw":
                label = f"HNSW (m={params.get('m', 'N/A')})"
                color = 'blue'
            elif index_type == "ivfflat":
                label = f"IVFFlat (lists={params.get('lists', 'N/A')})"
                color = 'red'
            else:
                label = index_type
                color = 'gray'

            configs.append(label)
            sizes.append(r["metrics"].get("index_size_mb", 0))
            colors.append(color)

        fig = go.Figure(data=[
            go.Bar(
                x=configs,
                y=sizes,
                marker_color=colors,
                text=[f"{s:.1f} MB" for s in sizes],
                textposition='auto',
            )
        ])

        fig.update_layout(
            title="Index Size Comparison",
            xaxis_title="Configuration",
            yaxis_title="Size (MB)",
            showlegend=False,
            height=400
        )

        return fig

    def generate_html_report(self, output_file: str):
        """Generate complete HTML report"""
        # Create all visualizations
        recall_qps_fig = self.create_recall_vs_qps_plot()
        build_time_fig = self.create_build_time_comparison()
        sensitivity_fig = self.create_parameter_sensitivity_plot()
        latency_fig = self.create_latency_distribution_plot()
        size_fig = self.create_index_size_comparison()

        # Get metadata for report header
        dataset_info = self.metadata.get("dataset", {})
        pgvector_version = self.metadata.get("pgvector_version", "unknown")
        timestamp = self.metadata.get("timestamp", "unknown")

        # Build HTML report
        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>pgvector Benchmark Report</title>
    <script src="https://cdn.plot.ly/plotly-latest.min.js"></script>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
            background-color: #f5f5f5;
        }}
        h1 {{
            color: #333;
            border-bottom: 3px solid #4CAF50;
            padding-bottom: 10px;
        }}
        h2 {{
            color: #555;
            margin-top: 30px;
            border-bottom: 1px solid #ddd;
            padding-bottom: 5px;
        }}
        .metadata {{
            background-color: white;
            padding: 20px;
            border-radius: 5px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
            margin-bottom: 20px;
        }}
        .metadata-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 15px;
        }}
        .metadata-item {{
            padding: 10px;
            background-color: #f9f9f9;
            border-radius: 3px;
        }}
        .metadata-label {{
            font-weight: bold;
            color: #666;
            font-size: 0.9em;
        }}
        .metadata-value {{
            color: #333;
            font-size: 1.1em;
            margin-top: 5px;
        }}
        .chart-container {{
            background-color: white;
            padding: 20px;
            margin-bottom: 20px;
            border-radius: 5px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .summary {{
            background-color: #e7f3ff;
            padding: 15px;
            border-left: 4px solid #2196F3;
            margin-bottom: 20px;
            border-radius: 3px;
        }}
    </style>
</head>
<body>
    <h1>pgvector Benchmark Report</h1>

    <div class="metadata">
        <h2>Benchmark Metadata</h2>
        <div class="metadata-grid">
            <div class="metadata-item">
                <div class="metadata-label">pgvector Version</div>
                <div class="metadata-value">{pgvector_version}</div>
            </div>
            <div class="metadata-item">
                <div class="metadata-label">Dataset</div>
                <div class="metadata-value">{dataset_info.get('table', 'N/A')}</div>
            </div>
            <div class="metadata-item">
                <div class="metadata-label">Total Rows</div>
                <div class="metadata-value">{dataset_info.get('rows', 'N/A'):,}</div>
            </div>
            <div class="metadata-item">
                <div class="metadata-label">Dimensions</div>
                <div class="metadata-value">{dataset_info.get('dimensions', 'N/A')}</div>
            </div>
            <div class="metadata-item">
                <div class="metadata-label">Timestamp</div>
                <div class="metadata-value">{timestamp}</div>
            </div>
        </div>
    </div>

    <div class="summary">
        <h3>Key Findings</h3>
        <p>This report shows the performance characteristics of pgvector indexes on your dataset.
        Use the Recall vs. QPS plot to find the optimal balance between accuracy and speed for your use case.</p>
    </div>

    <div class="chart-container">
        <div id="recall-qps-chart"></div>
    </div>

    <div class="chart-container">
        <div id="build-time-chart"></div>
    </div>

    <div class="chart-container">
        <div id="latency-chart"></div>
    </div>

    <div class="chart-container">
        <div id="sensitivity-chart"></div>
    </div>

    <div class="chart-container">
        <div id="size-chart"></div>
    </div>

    <script>
        {self._fig_to_js(recall_qps_fig, 'recall-qps-chart')}
        {self._fig_to_js(build_time_fig, 'build-time-chart')}
        {self._fig_to_js(latency_fig, 'latency-chart')}
        {self._fig_to_js(sensitivity_fig, 'sensitivity-chart')}
        {self._fig_to_js(size_fig, 'size-chart')}
    </script>
</body>
</html>
"""

        # Write to file
        with open(output_file, 'w') as f:
            f.write(html_content)

        print(f"HTML report generated: {output_file}")

    def _fig_to_js(self, fig: go.Figure, div_id: str) -> str:
        """Convert plotly figure to JavaScript"""
        fig_json = fig.to_json()
        return f"Plotly.newPlot('{div_id}', {fig_json});"


def main():
    parser = argparse.ArgumentParser(
        description="Generate HTML visualization report from pgvector benchmark results"
    )
    parser.add_argument("results_file", help="Input JSON results file")
    parser.add_argument("--output", "-o", default="benchmark_report.html",
                       help="Output HTML file (default: benchmark_report.html)")

    args = parser.parse_args()

    # Check if results file exists
    if not Path(args.results_file).exists():
        print(f"Error: Results file not found: {args.results_file}", file=sys.stderr)
        sys.exit(1)

    # Generate report
    visualizer = BenchmarkVisualizer(args.results_file)
    visualizer.generate_html_report(args.output)


if __name__ == "__main__":
    main()
