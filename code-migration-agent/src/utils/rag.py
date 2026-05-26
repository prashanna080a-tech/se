"""
RAG (Retrieval-Augmented Generation) system for migration patterns.

The RAG system stores:
1. Previously successful C→Rust translations (few-shot examples)
2. Common idiom mappings
3. Error-fix patterns (compiler error → fix that worked)
4. Project-specific conventions

This dramatically improves translation quality because:
- The LLM sees examples of similar code that was already translated
- Common patterns get consistent translations across the codebase
- Fixes for recurring compiler errors are cached and reused
"""

from __future__ import annotations

from typing import Any, Optional
from dataclasses import dataclass, field
import hashlib


@dataclass
class TranslationPattern:
    """A stored C→Rust translation pattern for RAG retrieval."""
    id: str = ""
    c_code: str = ""
    rust_code: str = ""
    pattern_type: str = ""  # idiom, function, struct, error_handling, etc.
    tags: list[str] = field(default_factory=list)
    quality_score: float = 0.0  # 0-1, based on compilation success + test passage
    embedding: list[float] = field(default_factory=list)  # Vector embedding


@dataclass
class ErrorFixPattern:
    """A stored compiler error → fix mapping."""
    error_code: str = ""        # e.g., E0308
    error_context: str = ""     # The code that caused the error
    fix_applied: str = ""       # The code change that fixed it
    success_count: int = 0      # Times this fix worked
    failure_count: int = 0      # Times this fix didn't work


class MigrationRAG:
    """
    RAG system for code migration.
    
    Architecture:
    ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
    │   Embed C    │────▶│  Vector DB   │────▶│  Retrieve    │
    │   Source     │     │  (ChromaDB)  │     │  Similar     │
    └──────────────┘     └──────────────┘     └──────────────┘
                                                     │
                                                     ▼
    ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
    │   Generate   │◀────│  Augment     │◀────│  Rank &      │
    │   Prompt     │     │  Context     │     │  Filter      │
    └──────────────┘     └──────────────┘     └──────────────┘
    """

    def __init__(self, collection_name: str = "migration_patterns"):
        self.collection_name = collection_name
        self._patterns: list[TranslationPattern] = []
        self._error_fixes: list[ErrorFixPattern] = []
        # In production: initialize ChromaDB/Pinecone client

    async def find_similar_translations(
        self,
        c_code: str,
        top_k: int = 5,
        min_quality: float = 0.7,
    ) -> list[TranslationPattern]:
        """
        Find similar previously-translated code for few-shot examples.
        
        Uses semantic similarity (embedding distance) to find C code
        that is structurally similar to the input, then returns the
        corresponding Rust translations.
        """
        # In production:
        # 1. Embed the input C code
        # 2. Query vector DB for nearest neighbors
        # 3. Filter by quality score
        # 4. Return top-k results
        
        results = [
            p for p in self._patterns
            if p.quality_score >= min_quality
        ][:top_k]
        
        return results

    async def find_error_fix(
        self,
        error_code: str,
        error_context: str,
    ) -> Optional[ErrorFixPattern]:
        """
        Find a previously successful fix for a compiler error.
        
        This creates a feedback loop: every time a translation fails
        and is fixed, the fix is stored for future use.
        """
        for fix in self._error_fixes:
            if fix.error_code == error_code and fix.success_count > fix.failure_count:
                return fix
        return None

    async def store_successful_translation(
        self,
        c_code: str,
        rust_code: str,
        pattern_type: str = "function",
        tags: Optional[list[str]] = None,
    ):
        """
        Store a validated translation for future RAG retrieval.
        
        Called after a translation passes all validation stages.
        """
        pattern = TranslationPattern(
            id=hashlib.sha256(c_code.encode()).hexdigest()[:16],
            c_code=c_code,
            rust_code=rust_code,
            pattern_type=pattern_type,
            tags=tags or [],
            quality_score=1.0,
        )
        self._patterns.append(pattern)
        # In production: embed and store in vector DB

    async def store_error_fix(
        self,
        error_code: str,
        error_context: str,
        fix_applied: str,
        success: bool,
    ):
        """Store a compiler error fix (successful or not) for learning."""
        # Find existing or create new
        existing = next(
            (f for f in self._error_fixes if f.error_code == error_code),
            None,
        )
        if existing:
            if success:
                existing.success_count += 1
            else:
                existing.failure_count += 1
        else:
            self._error_fixes.append(ErrorFixPattern(
                error_code=error_code,
                error_context=error_context,
                fix_applied=fix_applied,
                success_count=1 if success else 0,
                failure_count=0 if success else 1,
            ))

    def get_stats(self) -> dict[str, Any]:
        """Get RAG system statistics."""
        return {
            "total_patterns": len(self._patterns),
            "total_error_fixes": len(self._error_fixes),
            "avg_quality": (
                sum(p.quality_score for p in self._patterns) / len(self._patterns)
                if self._patterns else 0.0
            ),
            "most_common_errors": sorted(
                [(f.error_code, f.success_count) for f in self._error_fixes],
                key=lambda x: x[1],
                reverse=True,
            )[:10],
        }
