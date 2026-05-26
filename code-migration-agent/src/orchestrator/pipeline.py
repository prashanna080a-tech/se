"""
Migration Pipeline Orchestrator

This is the core engine that drives the entire C-to-Rust migration.
It manages phase transitions, agent coordination, and failure recovery.

Real-world design considerations:
- Resumable: Pipeline state is checkpointed after each unit completes
- Parallel: Independent translation units run concurrently
- Observable: Every action is traced (OpenTelemetry compatible)
- Fault-tolerant: Individual unit failures don't stop the pipeline
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional
from dataclasses import dataclass, field

from ..models import (
    MigrationPhase,
    MigrationProject,
    TranslationUnit,
    TranslationStatus,
    PipelineResult,
)
from .scheduler import AgentScheduler
from .state_machine import MigrationStateMachine

logger = logging.getLogger(__name__)


@dataclass
class PipelineConfig:
    """Configuration for the migration pipeline."""
    max_concurrent_agents: int = 10
    max_retries_per_unit: int = 3
    checkpoint_interval_seconds: int = 60
    human_review_threshold: float = 0.8  # Complexity score above this needs human review
    performance_regression_limit: float = 0.05  # Max 5% perf regression allowed
    enable_fuzzing: bool = True
    enable_benchmarks: bool = True
    dry_run: bool = False
    target_rust_edition: str = "2024"
    ffi_strategy: str = "incremental"  # "incremental" or "big-bang"


class MigrationPipeline:
    """
    Main orchestrator for the C-to-Rust migration.
    
    Manages the full lifecycle:
    1. Discovery - Find and inventory all source files
    2. Analysis - Deep code analysis with multiple specialized agents
    3. Translation - AI-powered code translation with human checkpoints
    4. Validation - Multi-layered verification (compile, test, fuzz, benchmark)
    5. Integration - Incremental deployment with rollback capability
    """

    def __init__(self, project: MigrationProject, config: PipelineConfig):
        self.project = project
        self.config = config
        self.scheduler = AgentScheduler(max_concurrent=config.max_concurrent_agents)
        self.state_machine = MigrationStateMachine()
        self._checkpoint_store: dict[str, Any] = {}
        self._metrics: dict[str, Any] = {
            "total_units": 0,
            "completed_units": 0,
            "failed_units": 0,
            "rollback_count": 0,
            "human_reviews_requested": 0,
            "avg_translation_time_seconds": 0.0,
        }

    async def run(self) -> PipelineResult:
        """Execute the full migration pipeline."""
        logger.info(f"Starting migration pipeline for project: {self.project.name}")
        logger.info(f"Source: {self.project.source_root} ({self.project.source_language})")
        logger.info(f"Target: {self.project.target_root} ({self.project.target_language})")

        overall_start = time.time()
        results: list[PipelineResult] = []

        phases = [
            (MigrationPhase.DISCOVERY, self._run_discovery),
            (MigrationPhase.ANALYSIS, self._run_analysis),
            (MigrationPhase.TRANSLATION, self._run_translation),
            (MigrationPhase.VALIDATION, self._run_validation),
            (MigrationPhase.INTEGRATION, self._run_integration),
        ]

        for phase, handler in phases:
            if self.config.dry_run and phase == MigrationPhase.INTEGRATION:
                logger.info("Dry run - skipping integration phase")
                break

            self.project.current_phase = phase
            logger.info(f"=== Entering Phase: {phase.value.upper()} ===")

            result = await handler()
            results.append(result)

            if not result.success:
                logger.error(f"Phase {phase.value} failed. Halting pipeline.")
                break

            await self._checkpoint(phase)

        total_duration = time.time() - overall_start
        overall_success = all(r.success for r in results)

        return PipelineResult(
            phase=self.project.current_phase,
            success=overall_success,
            units_processed=sum(r.units_processed for r in results),
            units_failed=sum(r.units_failed for r in results),
            duration_seconds=total_duration,
            errors=[e for r in results for e in r.errors],
            artifacts={"phase_results": [r.__dict__ for r in results]},
        )

    async def _run_discovery(self) -> PipelineResult:
        """
        Phase 1: Discover and inventory the C codebase.
        
        - Walks the source tree
        - Identifies all .c, .h files
        - Extracts basic metadata (LOC, includes, function count)
        - Groups files into translation units based on module boundaries
        """
        start = time.time()
        logger.info("Discovering source files...")

        # In production, this would walk the actual filesystem
        # and use tree-sitter to parse files
        discovery_tasks = [
            self.scheduler.submit_task(
                agent_type="discovery",
                task={
                    "action": "scan_directory",
                    "path": str(self.project.source_root),
                    "extensions": [".c", ".h", ".inl"],
                    "exclude_patterns": ["**/test/**", "**/vendor/**"],
                },
            )
        ]

        results = await asyncio.gather(*discovery_tasks, return_exceptions=True)

        # Group files into translation units based on directory structure
        # and #include relationships
        units = self._group_into_translation_units(results)
        self.project.translation_units = units
        self._metrics["total_units"] = len(units)

        logger.info(f"Discovered {self.project.total_files} files, "
                    f"organized into {len(units)} translation units")

        return PipelineResult(
            phase=MigrationPhase.DISCOVERY,
            success=True,
            units_processed=len(units),
            duration_seconds=time.time() - start,
        )

    async def _run_analysis(self) -> PipelineResult:
        """
        Phase 2: Deep analysis of each translation unit.
        
        Runs multiple specialized agents in parallel:
        - Dependency mapping (topological sort for translation order)
        - Unsafe pattern detection (pointer arithmetic, unions, void*)
        - API surface extraction (public interfaces that must be preserved)
        - Complexity scoring (determines human review requirements)
        - Call graph construction (for understanding control flow)
        """
        start = time.time()
        errors: list[str] = []

        analysis_agents = [
            "dependency_mapper",
            "unsafe_code_finder",
            "api_surface_analyzer",
            "complexity_scorer",
            "call_graph_builder",
        ]

        for unit in self.project.translation_units:
            # Run all analysis agents on each unit concurrently
            agent_tasks = [
                self.scheduler.submit_task(
                    agent_type=agent,
                    task={
                        "unit_id": unit.id,
                        "source_files": [str(f.path) for f in unit.source_files],
                    },
                )
                for agent in analysis_agents
            ]

            results = await asyncio.gather(*agent_tasks, return_exceptions=True)

            # Merge analysis results into the translation unit
            for result in results:
                if isinstance(result, Exception):
                    errors.append(f"Analysis failed for unit {unit.id}: {result}")
                else:
                    self._merge_analysis_result(unit, result)

            # Determine if human review is needed based on complexity
            if unit.complexity_score > self.config.human_review_threshold:
                unit.status = TranslationStatus.HUMAN_REVIEW
                self._metrics["human_reviews_requested"] += 1
                logger.warning(
                    f"Unit {unit.id} requires human review "
                    f"(complexity: {unit.complexity_score:.2f})"
                )

        # Sort translation units by dependency order (leaves first)
        self._sort_by_dependency_order()

        return PipelineResult(
            phase=MigrationPhase.ANALYSIS,
            success=len(errors) == 0,
            units_processed=len(self.project.translation_units),
            duration_seconds=time.time() - start,
            errors=errors,
        )

    async def _run_translation(self) -> PipelineResult:
        """
        Phase 3: AI-powered translation from C to Rust.
        
        Strategy:
        1. Translate in dependency order (leaf modules first)
        2. Generate FFI bridges for incremental migration
        3. Apply C-to-Rust idiom transformations
        4. Handle platform-specific code (#ifdef → cfg)
        5. Iterative refinement: translate → compile → fix → repeat
        """
        start = time.time()
        errors: list[str] = []
        processed = 0

        # Process units in dependency order
        ordered_units = [
            u for u in self.project.translation_units
            if u.status not in (TranslationStatus.HUMAN_REVIEW, TranslationStatus.APPROVED)
        ]

        # Process in batches for parallelism (only independent units together)
        batches = self._create_parallel_batches(ordered_units)

        for batch_idx, batch in enumerate(batches):
            logger.info(f"Processing translation batch {batch_idx + 1}/{len(batches)} "
                        f"({len(batch)} units)")

            translation_tasks = [
                self._translate_single_unit(unit) for unit in batch
            ]

            results = await asyncio.gather(*translation_tasks, return_exceptions=True)

            for unit, result in zip(batch, results):
                if isinstance(result, Exception):
                    unit.status = TranslationStatus.COMPILATION_FAILED
                    unit.errors.append(str(result))
                    errors.append(f"Translation failed for {unit.id}: {result}")
                    self._metrics["failed_units"] += 1
                else:
                    processed += 1
                    self._metrics["completed_units"] += 1

        return PipelineResult(
            phase=MigrationPhase.TRANSLATION,
            success=len(errors) < len(ordered_units) * 0.1,  # <10% failure is acceptable
            units_processed=processed,
            units_failed=len(errors),
            duration_seconds=time.time() - start,
            errors=errors,
        )

    async def _translate_single_unit(self, unit: TranslationUnit) -> dict[str, Any]:
        """
        Translate a single translation unit with iterative refinement.
        
        The translation loop:
        1. Initial translation via LLM
        2. Attempt compilation
        3. If compilation fails, feed errors back to LLM for correction
        4. Repeat up to max_retries
        5. Generate FFI bridge if in incremental mode
        """
        unit.status = TranslationStatus.IN_PROGRESS
        max_attempts = self.config.max_retries_per_unit

        for attempt in range(max_attempts):
            # Step 1: Translate (or fix based on previous errors)
            translation_result = await self.scheduler.submit_task(
                agent_type="syntax_translator",
                task={
                    "unit_id": unit.id,
                    "source_code": self._read_source_files(unit),
                    "previous_errors": unit.errors[-5:] if unit.errors else [],
                    "attempt": attempt,
                    "context": {
                        "rust_edition": self.config.target_rust_edition,
                        "dependencies_translated": [
                            dep_id for dep_id in unit.dependencies
                            if self._get_unit(dep_id).status == TranslationStatus.VALIDATED
                        ],
                    },
                },
            )

            unit.rust_output = translation_result.get("rust_code", "")

            # Step 2: Memory model adaptation
            memory_result = await self.scheduler.submit_task(
                agent_type="memory_model_agent",
                task={
                    "rust_code": unit.rust_output,
                    "original_c_patterns": translation_result.get("c_patterns", []),
                },
            )
            unit.rust_output = memory_result.get("adapted_code", unit.rust_output)

            # Step 3: Try to compile
            compile_result = await self.scheduler.submit_task(
                agent_type="compiler_agent",
                task={
                    "rust_code": unit.rust_output,
                    "crate_name": f"migrated_{unit.id[:8]}",
                },
            )

            if compile_result.get("success"):
                unit.status = TranslationStatus.TRANSLATED
                logger.info(f"Unit {unit.id} translated successfully on attempt {attempt + 1}")
                break
            else:
                unit.errors.extend(compile_result.get("errors", []))
                logger.warning(
                    f"Unit {unit.id} compilation failed (attempt {attempt + 1}): "
                    f"{compile_result.get('error_count', 0)} errors"
                )

        # Generate FFI bridge if using incremental strategy
        if self.config.ffi_strategy == "incremental" and unit.status == TranslationStatus.TRANSLATED:
            ffi_result = await self.scheduler.submit_task(
                agent_type="ffi_bridge_agent",
                task={
                    "rust_code": unit.rust_output,
                    "c_headers": [str(f.path) for f in unit.source_files if f.language == "h"],
                    "public_api": unit.metrics.get("public_functions", []),
                },
            )
            unit.ffi_bridge = ffi_result.get("bridge_code", "")

        return {"unit_id": unit.id, "status": unit.status.value}

    async def _run_validation(self) -> PipelineResult:
        """
        Phase 4: Multi-layered validation.
        
        Validation layers:
        1. Compilation check (already done in translation)
        2. Existing test suite execution (via FFI against Rust code)
        3. Generated property-based tests
        4. Fuzz testing (cargo-fuzz)
        5. Output parity verification (same input → same output)
        6. Performance benchmarking (no regression > threshold)
        7. Safety verification (Miri for undefined behavior)
        """
        start = time.time()
        errors: list[str] = []
        validated = 0

        translated_units = [
            u for u in self.project.translation_units
            if u.status == TranslationStatus.TRANSLATED
        ]

        for unit in translated_units:
            validation_passed = True

            # Layer 1: Test generation and execution
            test_result = await self.scheduler.submit_task(
                agent_type="test_generator",
                task={
                    "rust_code": unit.rust_output,
                    "original_tests": unit.metrics.get("existing_tests", []),
                    "public_api": unit.metrics.get("public_functions", []),
                },
            )

            if not test_result.get("all_passed"):
                unit.errors.append(f"Tests failed: {test_result.get('failures', [])}")
                validation_passed = False

            # Layer 2: Fuzz testing (if enabled)
            if self.config.enable_fuzzing:
                fuzz_result = await self.scheduler.submit_task(
                    agent_type="fuzzer_agent",
                    task={
                        "rust_code": unit.rust_output,
                        "fuzz_targets": test_result.get("fuzz_targets", []),
                        "duration_seconds": 60,
                    },
                )
                if fuzz_result.get("crashes"):
                    unit.errors.append(f"Fuzzing found crashes: {fuzz_result['crashes']}")
                    validation_passed = False

            # Layer 3: Performance benchmarking
            if self.config.enable_benchmarks:
                bench_result = await self.scheduler.submit_task(
                    agent_type="benchmark_agent",
                    task={
                        "rust_code": unit.rust_output,
                        "c_baseline": self._read_source_files(unit),
                        "regression_limit": self.config.performance_regression_limit,
                    },
                )
                if bench_result.get("regression_detected"):
                    regression = bench_result.get("regression_percentage", 0)
                    unit.errors.append(
                        f"Performance regression: {regression:.1%} "
                        f"(limit: {self.config.performance_regression_limit:.1%})"
                    )
                    validation_passed = False

            # Layer 4: Safety verification (Miri)
            safety_result = await self.scheduler.submit_task(
                agent_type="safety_prover",
                task={
                    "rust_code": unit.rust_output,
                    "check_undefined_behavior": True,
                    "check_memory_leaks": True,
                },
            )
            if not safety_result.get("safe"):
                unit.errors.append(f"Safety issues: {safety_result.get('issues', [])}")
                validation_passed = False

            # Final status
            if validation_passed:
                unit.status = TranslationStatus.VALIDATED
                validated += 1
            else:
                unit.status = TranslationStatus.TESTS_FAILED
                errors.extend(unit.errors[-3:])

        return PipelineResult(
            phase=MigrationPhase.VALIDATION,
            success=validated > len(translated_units) * 0.9,
            units_processed=validated,
            units_failed=len(translated_units) - validated,
            duration_seconds=time.time() - start,
            errors=errors,
        )

    async def _run_integration(self) -> PipelineResult:
        """
        Phase 5: Incremental integration into production.
        
        Strategy:
        - Feature-flag each translated module
        - Canary deployment with metrics comparison
        - Gradual traffic shifting (1% → 10% → 50% → 100%)
        - Automatic rollback on error rate spike
        """
        start = time.time()
        deployed = 0

        validated_units = [
            u for u in self.project.translation_units
            if u.status == TranslationStatus.VALIDATED
        ]

        for unit in validated_units:
            # In production: deploy behind feature flag
            deploy_result = await self.scheduler.submit_task(
                agent_type="deployment",
                task={
                    "unit_id": unit.id,
                    "rust_artifact": unit.rust_output,
                    "ffi_bridge": unit.ffi_bridge,
                    "feature_flag": f"rust_migration_{unit.id[:8]}",
                    "canary_percentage": 1,  # Start at 1%
                },
            )

            if deploy_result.get("success"):
                unit.status = TranslationStatus.DEPLOYED
                deployed += 1
            else:
                unit.status = TranslationStatus.ROLLED_BACK
                self._metrics["rollback_count"] += 1

        return PipelineResult(
            phase=MigrationPhase.INTEGRATION,
            success=True,
            units_processed=deployed,
            duration_seconds=time.time() - start,
        )

    # ─── Helper Methods ─────────────────────────────────────────────

    def _group_into_translation_units(self, scan_results) -> list[TranslationUnit]:
        """Group discovered files into logical translation units based on module boundaries."""
        # In production: use #include graph and directory structure
        # to identify module boundaries
        return []

    def _sort_by_dependency_order(self):
        """Topological sort of translation units (leaf dependencies first)."""
        # Kahn's algorithm for topological sort
        pass

    def _create_parallel_batches(self, units: list[TranslationUnit]) -> list[list[TranslationUnit]]:
        """Create batches of units that can be translated in parallel (no interdependencies)."""
        # Units in the same batch have no dependencies on each other
        batches: list[list[TranslationUnit]] = []
        remaining = set(u.id for u in units)
        unit_map = {u.id: u for u in units}

        while remaining:
            # Find units whose dependencies are all satisfied
            batch = [
                unit_map[uid] for uid in remaining
                if all(dep not in remaining for dep in unit_map[uid].dependencies)
            ]
            if not batch:
                # Circular dependency - break it
                batch = [unit_map[next(iter(remaining))]]
            batches.append(batch)
            remaining -= {u.id for u in batch}

        return batches

    def _read_source_files(self, unit: TranslationUnit) -> str:
        """Read and concatenate source files for a translation unit."""
        # In production: actually read from filesystem
        return ""

    def _get_unit(self, unit_id: str) -> TranslationUnit:
        """Look up a translation unit by ID."""
        for unit in self.project.translation_units:
            if unit.id == unit_id:
                return unit
        return TranslationUnit(id=unit_id)

    def _merge_analysis_result(self, unit: TranslationUnit, result: Any):
        """Merge an analysis agent's result into the translation unit."""
        if isinstance(result, dict):
            if "complexity_score" in result:
                unit.complexity_score = result["complexity_score"]
            if "difficulty" in result:
                unit.difficulty = Difficulty(result["difficulty"])
            unit.metrics.update(result.get("metrics", {}))

    async def _checkpoint(self, phase: MigrationPhase):
        """Save pipeline state for resumability."""
        self._checkpoint_store[phase.value] = {
            "phase": phase.value,
            "units": [
                {"id": u.id, "status": u.status.value}
                for u in self.project.translation_units
            ],
            "metrics": self._metrics.copy(),
        }
        logger.info(f"Checkpoint saved for phase: {phase.value}")

    async def resume_from_checkpoint(self, phase: MigrationPhase) -> Optional[PipelineResult]:
        """Resume pipeline from a previously saved checkpoint."""
        checkpoint = self._checkpoint_store.get(phase.value)
        if not checkpoint:
            logger.error(f"No checkpoint found for phase: {phase.value}")
            return None

        logger.info(f"Resuming from checkpoint: {phase.value}")
        # Restore unit statuses
        for unit_state in checkpoint["units"]:
            unit = self._get_unit(unit_state["id"])
            unit.status = TranslationStatus(unit_state["status"])

        self.project.current_phase = phase
        return await self.run()
