"""
Unsafe Code Detector Agent

Identifies C code patterns that are inherently unsafe and require special
handling during translation to Rust. This is the most critical analysis
agent because these patterns determine translation difficulty.

Categories of unsafe patterns:
1. Raw pointer arithmetic (ptr + offset, ptr[i])
2. Manual memory management (malloc/free/realloc)
3. Type punning through unions or void* casts
4. Global mutable state
5. Undefined behavior (signed overflow, null deref, buffer overrun)
6. Concurrency without synchronization
7. Variadic functions (printf-style)
8. Goto/longjmp control flow
9. Inline assembly
10. Bit-level manipulation and type reinterpretation
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


# Pattern definitions for static analysis (tree-sitter queries in production)
UNSAFE_PATTERNS = {
    "pointer_arithmetic": {
        "description": "Raw pointer arithmetic (ptr++, ptr + n, *(ptr + offset))",
        "severity": "high",
        "rust_equivalent": "Slice indexing with bounds check, or unsafe block with raw pointers",
        "migration_strategy": "Convert to slice/iterator where possible, unsafe block otherwise",
    },
    "manual_memory": {
        "description": "malloc/calloc/realloc/free calls",
        "severity": "high",
        "rust_equivalent": "Box, Vec, or custom allocator",
        "migration_strategy": "Map allocation patterns to Rust ownership (Box for single, Vec for arrays)",
    },
    "void_star_cast": {
        "description": "void* used as generic type erasure",
        "severity": "medium",
        "rust_equivalent": "Generics, trait objects (dyn Trait), or Any",
        "migration_strategy": "Analyze usage to determine if generics or trait objects are appropriate",
    },
    "global_mutable_state": {
        "description": "Global variables modified by multiple functions",
        "severity": "high",
        "rust_equivalent": "Mutex<T>, RwLock<T>, or atomic types",
        "migration_strategy": "Wrap in synchronization primitive, or refactor to pass state explicitly",
    },
    "union_type_punning": {
        "description": "Union used for reinterpreting memory",
        "severity": "medium",
        "rust_equivalent": "Enum for tagged unions, transmute for raw reinterpretation",
        "migration_strategy": "Use Rust enum if variant is known, unsafe transmute if truly needed",
    },
    "goto_control_flow": {
        "description": "goto statements for complex control flow",
        "severity": "medium",
        "rust_equivalent": "Labeled loops, early returns, or state machines",
        "migration_strategy": "Restructure into labeled blocks or extract into state machine",
    },
    "buffer_operations": {
        "description": "memcpy/memmove/memset on raw buffers",
        "severity": "high",
        "rust_equivalent": "slice::copy_from_slice, Vec::extend_from_slice",
        "migration_strategy": "Replace with safe slice operations, verify bounds",
    },
    "variadic_functions": {
        "description": "Functions with ... (va_list, va_start, va_end)",
        "severity": "medium",
        "rust_equivalent": "Macro, generic function, or builder pattern",
        "migration_strategy": "Redesign API - Rust doesn't support C-style variadics safely",
    },
    "inline_assembly": {
        "description": "asm/asm volatile blocks",
        "severity": "critical",
        "rust_equivalent": "core::arch::asm! macro",
        "migration_strategy": "Use Rust inline assembly or keep as extern C function",
    },
    "signal_handling": {
        "description": "signal/sigaction handlers with global state",
        "severity": "high",
        "rust_equivalent": "signal-hook crate or platform-specific handling",
        "migration_strategy": "Use signal-hook crate for safe signal handling",
    },
    "setjmp_longjmp": {
        "description": "Non-local jumps for error handling",
        "severity": "high",
        "rust_equivalent": "Result<T, E> / panic / catch_unwind",
        "migration_strategy": "Replace with Result-based error propagation",
    },
    "bitfield_structs": {
        "description": "Struct bit-fields for compact representation",
        "severity": "low",
        "rust_equivalent": "bitflags crate or manual bit manipulation",
        "migration_strategy": "Use bitflags! macro or custom bit-field struct with getters/setters",
    },
}


class UnsafeCodeDetectorAgent(BaseAgent):
    """
    Detects unsafe C patterns and recommends Rust migration strategies.
    
    For each detected pattern, provides:
    - Location (file:line)
    - Pattern category
    - Severity (how hard to translate)
    - Recommended Rust equivalent
    - Migration strategy
    """

    SYSTEM_PROMPT = """You are a C-to-Rust safety analysis expert. Your job is to identify 
unsafe code patterns in C source code that require special attention during migration to Rust.

For each unsafe pattern found, provide:
1. Pattern type (from the known categories)
2. Exact location (function name, approximate line)
3. Severity: critical/high/medium/low
4. What the C code is doing
5. Recommended Rust equivalent
6. Migration strategy (step by step)
7. Whether this can be automated or needs human review

Focus on patterns that affect MEMORY SAFETY and UNDEFINED BEHAVIOR.
Prioritize findings by severity.

Output as JSON array of findings.
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        source_code = task.get("source_code", "")
        source_files = task.get("source_files", [])

        # Include known pattern definitions for reference
        pattern_descriptions = "\n".join(
            f"- {name}: {info['description']} → {info['rust_equivalent']}"
            for name, info in UNSAFE_PATTERNS.items()
        )

        prompt = f"""{self.SYSTEM_PROMPT}

Known unsafe pattern categories:
{pattern_descriptions}

Source files to analyze:
{chr(10).join(f'- {f}' for f in source_files)}

```c
{source_code}
```

Analyze this code and identify ALL unsafe patterns. For each one, provide the structured analysis.
Consider the context: this code will be migrated to Rust {context.rust_edition}.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse unsafe pattern findings from LLM response."""
        # In production: JSON extraction and validation
        return {
            "success": True,
            "findings": [],
            "summary": {
                "total_unsafe_patterns": 0,
                "critical": 0,
                "high": 0,
                "medium": 0,
                "low": 0,
                "automatable_percentage": 0.0,
                "requires_human_review": 0,
            },
            "difficulty": "moderate",
            "metrics": {
                "unsafe_density": 0.0,  # unsafe patterns per 100 LOC
                "estimated_unsafe_blocks_in_rust": 0,
            },
        }

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate that unsafe detection is thorough."""
        issues = []
        findings = output.get("findings", [])

        # Check that findings have required fields
        for i, finding in enumerate(findings):
            required_fields = ["pattern_type", "severity", "location"]
            missing = [f for f in required_fields if f not in finding]
            if missing:
                issues.append(f"Finding {i} missing fields: {missing}")

        return {"valid": len(issues) == 0, "issues": issues}
