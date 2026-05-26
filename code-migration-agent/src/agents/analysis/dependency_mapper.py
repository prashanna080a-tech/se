"""
Dependency Mapper Agent

Analyzes #include relationships, function call graphs, and data flow
to build a complete dependency map of the C codebase.

This is CRITICAL for determining translation order:
- Leaf modules (no dependencies) are translated first
- Modules are translated only after all their dependencies are done
- Circular dependencies are identified and flagged for human review

Real-world complexity at Microsoft scale:
- Windows kernel has ~30M LOC with deep include hierarchies
- Many implicit dependencies through void* and function pointers
- Platform-specific #ifdef trees create conditional dependencies
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


class DependencyMapperAgent(BaseAgent):
    """
    Maps all dependencies between C source files and modules.
    
    Outputs:
    - Include graph (which files include which)
    - Call graph (which functions call which)
    - Data flow graph (which structs are shared between modules)
    - Dependency ordering (topological sort)
    - Circular dependency warnings
    """

    SYSTEM_PROMPT = """You are a C code dependency analysis expert. Your job is to analyze 
C source code and produce a complete dependency map.

For each source file, identify:
1. Direct #include dependencies (both <system> and "local")
2. Function calls to other modules (cross-module calls)
3. Shared data structures (structs/unions passed between modules)
4. Global variable references
5. Macro dependencies (#define used across files)
6. Conditional compilation groups (#ifdef WIN32, #ifdef _POSIX_SOURCE, etc.)

Output format: JSON with the following structure:
{
  "files": [...],
  "include_graph": {"file": ["dependencies"]},
  "call_graph": {"function": ["called_functions"]},
  "shared_types": ["struct_names"],
  "circular_dependencies": [["cycle1"], ["cycle2"]],
  "suggested_translation_order": ["module1", "module2", ...],
  "module_boundaries": {"module_name": ["files"]}
}
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        source_files = task.get("source_files", [])
        source_code = task.get("source_code", "")

        prompt = f"""{self.SYSTEM_PROMPT}

Analyze the following C source files and produce a dependency map:

Files to analyze:
{chr(10).join(f'- {f}' for f in source_files)}

Source code:
```c
{source_code}
```

Additional context:
- Project: {context.project_name}
- Target: Migration to {context.target_language}
- We need to determine which modules can be translated independently
  and which must be translated together.

Produce the dependency analysis as JSON.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse dependency map from LLM response."""
        # In production: extract JSON from response, validate schema
        return {
            "success": True,
            "include_graph": {},
            "call_graph": {},
            "shared_types": [],
            "circular_dependencies": [],
            "suggested_translation_order": [],
            "module_boundaries": {},
            "metrics": {
                "total_dependencies": 0,
                "max_depth": 0,
                "circular_count": 0,
            },
        }

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate that the dependency map is complete and consistent."""
        issues = []

        # Check that all source files appear in the graph
        source_files = task.get("source_files", [])
        include_graph = output.get("include_graph", {})
        
        missing_files = set(source_files) - set(include_graph.keys())
        if missing_files:
            issues.append(f"Files missing from include graph: {missing_files}")

        # Check for self-dependencies
        for file, deps in include_graph.items():
            if file in deps:
                issues.append(f"Self-dependency detected: {file}")

        return {"valid": len(issues) == 0, "issues": issues}
