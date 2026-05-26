"""Core type definitions for the migration pipeline."""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional
from pathlib import Path
import uuid
from datetime import datetime


class MigrationPhase(Enum):
    DISCOVERY = "discovery"
    ANALYSIS = "analysis"
    TRANSLATION = "translation"
    VALIDATION = "validation"
    INTEGRATION = "integration"


class Difficulty(Enum):
    TRIVIAL = "trivial"          # Pure computation, no pointers
    MODERATE = "moderate"        # Simple pointer usage, clear ownership
    COMPLEX = "complex"          # Shared ownership, concurrency, unsafe patterns
    REQUIRES_REDESIGN = "redesign"  # Fundamentally incompatible with Rust safety


class TranslationStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    TRANSLATED = "translated"
    COMPILATION_FAILED = "compilation_failed"
    TESTS_FAILED = "tests_failed"
    VALIDATED = "validated"
    HUMAN_REVIEW = "human_review"
    APPROVED = "approved"
    DEPLOYED = "deployed"
    ROLLED_BACK = "rolled_back"


class AgentType(Enum):
    DEPENDENCY_MAPPER = "dependency_mapper"
    UNSAFE_CODE_FINDER = "unsafe_code_finder"
    API_SURFACE_ANALYZER = "api_surface_analyzer"
    COMPLEXITY_SCORER = "complexity_scorer"
    CALL_GRAPH_BUILDER = "call_graph_builder"
    SYNTAX_TRANSLATOR = "syntax_translator"
    MEMORY_MODEL_AGENT = "memory_model_agent"
    FFI_BRIDGE_AGENT = "ffi_bridge_agent"
    IDIOM_ADAPTER = "idiom_adapter"
    ERROR_MODEL_AGENT = "error_model_agent"
    COMPILER_AGENT = "compiler_agent"
    TEST_GENERATOR = "test_generator"
    FUZZER_AGENT = "fuzzer_agent"
    BENCHMARK_AGENT = "benchmark_agent"
    SAFETY_PROVER = "safety_prover"


@dataclass
class SourceFile:
    """Represents a C source file in the codebase."""
    path: Path
    language: str = "c"  # c, h, cpp
    lines_of_code: int = 0
    includes: list[str] = field(default_factory=list)
    defines: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    structs: list[str] = field(default_factory=list)
    has_unsafe_patterns: bool = False
    complexity_score: float = 0.0


@dataclass
class TranslationUnit:
    """A unit of work for translation - typically one module/file."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    source_files: list[SourceFile] = field(default_factory=list)
    target_path: Optional[Path] = None
    dependencies: list[str] = field(default_factory=list)  # IDs of dependent units
    difficulty: Difficulty = Difficulty.MODERATE
    status: TranslationStatus = TranslationStatus.PENDING
    priority: int = 0  # Higher = process first
    assigned_agent: Optional[str] = None
    rust_output: Optional[str] = None
    ffi_bridge: Optional[str] = None
    errors: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class AgentMessage:
    """Message passed between agents via the message bus."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    source_agent: str = ""
    target_agent: str = ""
    payload_type: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    priority: str = "normal"  # low, normal, high, critical
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=datetime.utcnow)
    retry_count: int = 0
    max_retries: int = 3


@dataclass
class MigrationProject:
    """Top-level project configuration."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    source_root: Path = Path(".")
    target_root: Path = Path(".")
    source_language: str = "c"
    target_language: str = "rust"
    total_files: int = 0
    total_loc: int = 0
    translation_units: list[TranslationUnit] = field(default_factory=list)
    current_phase: MigrationPhase = MigrationPhase.DISCOVERY
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Result from a pipeline phase execution."""
    phase: MigrationPhase
    success: bool
    units_processed: int = 0
    units_failed: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)
    artifacts: dict[str, Any] = field(default_factory=dict)
