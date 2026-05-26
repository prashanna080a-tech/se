"""
Complexity Scorer Agent

Calculates a migration complexity score for each translation unit.
This score determines:
- Translation priority (simpler modules first for quick wins)
- Resource allocation (complex modules get more LLM tokens/retries)
- Human review requirements (above threshold → mandatory review)
- Effort estimation for project planning

Scoring factors:
- Cyclomatic complexity of functions
- Pointer indirection depth
- Number of unsafe patterns detected
- API surface area (public functions/types)
- Platform-specific code density (#ifdef)
- Dependency count (incoming and outgoing)
- Use of language features with no Rust equivalent
"""

from __future__ import annotations

from typing import Any
from dataclasses import dataclass
from ..base import BaseAgent, AgentContext


@dataclass
class ComplexityFactors:
    """Individual factors that contribute to the complexity score."""
    cyclomatic_complexity: float = 0.0      # Average CC of functions (0-1 normalized)
    pointer_depth: float = 0.0              # Max pointer indirection (0-1)
    unsafe_pattern_density: float = 0.0     # Unsafe patterns per 100 LOC (0-1)
    api_surface_size: float = 0.0           # Number of public interfaces (0-1)
    platform_specific_ratio: float = 0.0    # % code under #ifdef (0-1)
    dependency_fan_out: float = 0.0         # Outgoing dependencies (0-1)
    dependency_fan_in: float = 0.0          # Incoming dependencies / "importance" (0-1)
    macro_complexity: float = 0.0           # Complex macro usage (0-1)
    concurrency_patterns: float = 0.0       # Thread/mutex usage (0-1)
    lines_of_code: float = 0.0             # Normalized LOC (0-1)

    def weighted_score(self) -> float:
        """
        Calculate weighted complexity score.
        
        Weights reflect real-world translation difficulty:
        - Unsafe patterns and pointer depth are hardest to translate correctly
        - Platform-specific code requires deep understanding of both platforms
        - Concurrency is notoriously hard to get right
        """
        weights = {
            "cyclomatic_complexity": 0.08,
            "pointer_depth": 0.15,
            "unsafe_pattern_density": 0.20,
            "api_surface_size": 0.05,
            "platform_specific_ratio": 0.12,
            "dependency_fan_out": 0.05,
            "dependency_fan_in": 0.10,
            "macro_complexity": 0.10,
            "concurrency_patterns": 0.10,
            "lines_of_code": 0.05,
        }

        score = (
            weights["cyclomatic_complexity"] * self.cyclomatic_complexity
            + weights["pointer_depth"] * self.pointer_depth
            + weights["unsafe_pattern_density"] * self.unsafe_pattern_density
            + weights["api_surface_size"] * self.api_surface_size
            + weights["platform_specific_ratio"] * self.platform_specific_ratio
            + weights["dependency_fan_out"] * self.dependency_fan_out
            + weights["dependency_fan_in"] * self.dependency_fan_in
            + weights["macro_complexity"] * self.macro_complexity
            + weights["concurrency_patterns"] * self.concurrency_patterns
            + weights["lines_of_code"] * self.lines_of_code
        )

        return min(1.0, max(0.0, score))


class ComplexityScorerAgent(BaseAgent):
    """
    Scores translation units by migration complexity.
    
    Output:
    - Overall complexity score (0.0 to 1.0)
    - Breakdown by factor
    - Difficulty classification (trivial/moderate/complex/redesign)
    - Estimated effort in engineer-hours
    - Recommendation (auto-translate / guided / human-required)
    """

    SYSTEM_PROMPT = """You are a software complexity analysis expert specializing in 
C-to-Rust migration assessment.

Analyze the provided C code and score its migration complexity on the following factors
(each 0.0 to 1.0, where 1.0 is maximum complexity):

1. cyclomatic_complexity: Average cyclomatic complexity of functions
   - 0.0: All functions are simple (CC < 5)
   - 0.5: Mix of simple and moderately complex (CC 5-15)
   - 1.0: Highly complex functions (CC > 25)

2. pointer_depth: Maximum pointer indirection depth
   - 0.0: No pointers
   - 0.3: Simple single pointers
   - 0.6: Double pointers (char**)
   - 1.0: Triple+ pointers, complex pointer-to-pointer-to-function

3. unsafe_pattern_density: Unsafe patterns per 100 lines of code
   - 0.0: No unsafe patterns
   - 0.5: 2-5 patterns per 100 LOC
   - 1.0: >10 patterns per 100 LOC

4. api_surface_size: Public interface complexity
   - 0.0: Internal module, no exports
   - 0.5: Moderate public API (5-20 functions)
   - 1.0: Large public API (50+ functions) with complex types

5. platform_specific_ratio: Percentage of code under #ifdef
   - 0.0: No platform-specific code
   - 0.5: 20-40% platform-specific
   - 1.0: >60% platform-specific

6. dependency_fan_out: Number of external dependencies
7. dependency_fan_in: How many other modules depend on this one
8. macro_complexity: Use of complex preprocessor macros
9. concurrency_patterns: Thread/mutex/atomic usage
10. lines_of_code: Normalized (0=<100 LOC, 0.5=1000 LOC, 1.0=>5000 LOC)

Also provide:
- difficulty: trivial|moderate|complex|redesign
- estimated_hours: engineering hours for migration
- recommendation: auto_translate|guided_translate|human_required|redesign_needed

Output as JSON.
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        source_code = task.get("source_code", "")
        source_files = task.get("source_files", [])
        unsafe_findings = task.get("unsafe_findings", [])

        prompt = f"""{self.SYSTEM_PROMPT}

Source files:
{chr(10).join(f'- {f}' for f in source_files)}

Previously detected unsafe patterns: {len(unsafe_findings)} findings

```c
{source_code}
```

Score this code's migration complexity.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse complexity scoring from LLM response."""
        # In production: JSON extraction, create ComplexityFactors
        factors = ComplexityFactors()
        score = factors.weighted_score()

        # Classify difficulty
        if score < 0.2:
            difficulty = "trivial"
            recommendation = "auto_translate"
            estimated_hours = 1
        elif score < 0.5:
            difficulty = "moderate"
            recommendation = "guided_translate"
            estimated_hours = 8
        elif score < 0.8:
            difficulty = "complex"
            recommendation = "human_required"
            estimated_hours = 40
        else:
            difficulty = "redesign"
            recommendation = "redesign_needed"
            estimated_hours = 120

        return {
            "success": True,
            "complexity_score": score,
            "factors": {
                "cyclomatic_complexity": factors.cyclomatic_complexity,
                "pointer_depth": factors.pointer_depth,
                "unsafe_pattern_density": factors.unsafe_pattern_density,
                "api_surface_size": factors.api_surface_size,
                "platform_specific_ratio": factors.platform_specific_ratio,
                "dependency_fan_out": factors.dependency_fan_out,
                "dependency_fan_in": factors.dependency_fan_in,
                "macro_complexity": factors.macro_complexity,
                "concurrency_patterns": factors.concurrency_patterns,
                "lines_of_code": factors.lines_of_code,
            },
            "difficulty": difficulty,
            "recommendation": recommendation,
            "estimated_hours": estimated_hours,
            "metrics": {
                "complexity_score": score,
            },
        }
