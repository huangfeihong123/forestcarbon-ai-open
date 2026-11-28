from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.reports.renderers import write_boundary_guard_report
from app.schemas.common import StrictnessMode
from app.services.boundary_guard import summarize_feature_export


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render Boundary Guard Lite HTML report")
    parser.add_argument("--project-name", default="demo-project")
    parser.add_argument("--feature-export-file", default=str(ROOT / "data" / "templates" / "boundary_guard_features.json"))
    parser.add_argument("--planning-layer-file", default=str(ROOT / "data" / "templates" / "planning_layer_placeholder.json"))
    parser.add_argument("--road-exclusion-file", default=str(ROOT / "data" / "templates" / "road_exclusions_placeholder.json"))
    parser.add_argument("--strictness-mode", choices=["standard", "lite"], default="standard")
    parser.add_argument("--output-html-file", default=str(ROOT / "artifacts" / "reports" / "demo_boundary_guard_report.html"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = summarize_feature_export(
        project_name=args.project_name,
        strictness_mode=StrictnessMode(args.strictness_mode),
        feature_export_file=args.feature_export_file,
        planning_layer_file=args.planning_layer_file,
        road_exclusion_file=args.road_exclusion_file,
    )
    output_path = write_boundary_guard_report(summary, args.output_html_file)
    print(output_path)


if __name__ == "__main__":
    main()