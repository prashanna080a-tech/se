"""
Code Migration Agent - Entry Point

Usage:
    python main.py --config configs/migration.yaml
    python main.py --config configs/migration.yaml --dry-run
    python main.py --config configs/migration.yaml --resume-from analysis
    python main.py --config configs/migration.yaml --single-module utils/hash_table

This launches the migration pipeline orchestrator.
"""

import asyncio
import argparse
import logging
import sys
from pathlib import Path

import yaml

from src.models import MigrationProject, MigrationPhase
from src.orchestrator import MigrationPipeline
from src.orchestrator.pipeline import PipelineConfig


def setup_logging(level: str = "INFO"):
    """Configure structured logging."""
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s | %(levelname)-8s | %(name)-30s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )


def load_config(config_path: str) -> dict:
    """Load YAML configuration."""
    with open(config_path) as f:
        return yaml.safe_load(f)


def build_pipeline_config(raw_config: dict) -> PipelineConfig:
    """Build PipelineConfig from YAML config."""
    pipeline_cfg = raw_config.get("pipeline", {})
    return PipelineConfig(
        max_concurrent_agents=pipeline_cfg.get("max_concurrent_agents", 10),
        max_retries_per_unit=pipeline_cfg.get("max_retries_per_unit", 3),
        checkpoint_interval_seconds=pipeline_cfg.get("checkpoint_interval_seconds", 60),
        human_review_threshold=pipeline_cfg.get("human_review_threshold", 0.8),
        performance_regression_limit=pipeline_cfg.get("performance_regression_limit", 0.05),
        enable_fuzzing=pipeline_cfg.get("enable_fuzzing", True),
        enable_benchmarks=pipeline_cfg.get("enable_benchmarks", True),
        dry_run=pipeline_cfg.get("dry_run", False),
        target_rust_edition=raw_config.get("target", {}).get("rust_edition", "2024"),
        ffi_strategy=pipeline_cfg.get("ffi_strategy", "incremental"),
    )


def build_project(raw_config: dict) -> MigrationProject:
    """Build MigrationProject from YAML config."""
    project_cfg = raw_config.get("project", {})
    source_cfg = raw_config.get("source", {})
    target_cfg = raw_config.get("target", {})

    return MigrationProject(
        name=project_cfg.get("name", "unnamed"),
        source_root=Path(source_cfg.get("root", ".")),
        target_root=Path(target_cfg.get("root", "./rust-output")),
        source_language=project_cfg.get("source_language", "c"),
        target_language=project_cfg.get("target_language", "rust"),
    )


async def run_migration(args: argparse.Namespace):
    """Main migration execution."""
    logger = logging.getLogger("main")

    # Load configuration
    raw_config = load_config(args.config)
    pipeline_config = build_pipeline_config(raw_config)
    project = build_project(raw_config)

    # Apply CLI overrides
    if args.dry_run:
        pipeline_config.dry_run = True

    logger.info("=" * 70)
    logger.info(f"  CODE MIGRATION PIPELINE")
    logger.info(f"  Project: {project.name}")
    logger.info(f"  Source:  {project.source_language} ({project.source_root})")
    logger.info(f"  Target:  {project.target_language} ({project.target_root})")
    logger.info(f"  Strategy: {pipeline_config.ffi_strategy}")
    logger.info(f"  Dry Run: {pipeline_config.dry_run}")
    logger.info("=" * 70)

    # Create and run pipeline
    pipeline = MigrationPipeline(project=project, config=pipeline_config)

    # Resume from checkpoint if requested
    if args.resume_from:
        phase = MigrationPhase(args.resume_from)
        logger.info(f"Resuming from phase: {phase.value}")
        result = await pipeline.resume_from_checkpoint(phase)
    else:
        result = await pipeline.run()

    # Report results
    if result:
        logger.info("=" * 70)
        logger.info(f"  PIPELINE {'COMPLETED' if result.success else 'FAILED'}")
        logger.info(f"  Final Phase: {result.phase.value}")
        logger.info(f"  Units Processed: {result.units_processed}")
        logger.info(f"  Units Failed: {result.units_failed}")
        logger.info(f"  Duration: {result.duration_seconds:.1f}s")
        if result.errors:
            logger.info(f"  Errors ({len(result.errors)}):")
            for err in result.errors[:10]:
                logger.info(f"    - {err}")
        logger.info("=" * 70)

    return 0 if (result and result.success) else 1


def main():
    parser = argparse.ArgumentParser(
        description="AI-powered code migration from C to Rust",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  Full migration:
    python main.py --config configs/migration.yaml

  Dry run (no deployment):
    python main.py --config configs/migration.yaml --dry-run

  Resume from analysis phase:
    python main.py --config configs/migration.yaml --resume-from analysis

  Migrate single module:
    python main.py --config configs/migration.yaml --single-module utils/hash
        """,
    )
    parser.add_argument(
        "--config", "-c",
        default="configs/migration.yaml",
        help="Path to migration config YAML",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run analysis and translation but skip deployment",
    )
    parser.add_argument(
        "--resume-from",
        choices=["discovery", "analysis", "translation", "validation", "integration"],
        help="Resume from a specific pipeline phase",
    )
    parser.add_argument(
        "--single-module",
        help="Migrate only a single module (for testing)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)

    exit_code = asyncio.run(run_migration(args))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
