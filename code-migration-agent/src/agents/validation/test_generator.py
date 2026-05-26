"""
Test Generator Agent - Creates comprehensive tests for translated Rust code.

Testing strategy for migrated code:
1. PORT existing C tests → Rust test equivalents
2. GENERATE property-based tests (proptest) for invariant checking
3. CREATE integration tests verifying C/Rust output parity
4. BUILD fuzz targets for crash-finding
5. ADD benchmark tests for regression detection

The key insight: we have the ORIGINAL C code as our oracle.
Any input that produces different output in C vs Rust is a BUG.

Test layers:
┌─────────────────────────────────────────┐
│  Layer 5: Performance Benchmarks        │  ← No regression
├─────────────────────────────────────────┤
│  Layer 4: Fuzz Testing (cargo-fuzz)     │  ← No crashes/UB
├─────────────────────────────────────────┤
│  Layer 3: Parity Tests (C vs Rust)      │  ← Same behavior
├─────────────────────────────────────────┤
│  Layer 2: Property Tests (proptest)     │  ← Invariants hold
├─────────────────────────────────────────┤
│  Layer 1: Unit Tests (ported from C)    │  ← Basic correctness
└─────────────────────────────────────────┘
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


class TestGeneratorAgent(BaseAgent):
    """
    Generates multi-layer test suites for translated Rust code.
    
    Output:
    - Unit tests (mod tests { ... })
    - Property tests (proptest! { ... })
    - Integration tests (tests/ directory)
    - Fuzz targets (fuzz/ directory)
    - Benchmark harness (benches/)
    - Parity test framework (calls both C and Rust, diffs output)
    """

    SYSTEM_PROMPT = """You are a Rust testing expert specializing in migration validation.
Generate comprehensive tests for code that was translated from C to Rust.

TEST GENERATION RULES:

1. UNIT TESTS (inline mod tests):
   - Test every public function
   - Test edge cases: empty input, max values, null-equivalent (None)
   - Test error paths (invalid input should return Err, not panic)
   - Mirror any existing C tests exactly

2. PROPERTY TESTS (proptest):
   - Identify invariants that must ALWAYS hold
   - Generate arbitrary inputs
   - Example: "sorted output is always same length as input"
   - Example: "parse(serialize(x)) == x" (roundtrip)

3. PARITY TESTS (C vs Rust comparison):
   - Call the C function via FFI
   - Call the Rust equivalent
   - Assert outputs are identical for same inputs
   - Use representative inputs from production logs

4. FUZZ TARGETS:
   - One fuzz target per public function that takes bytes/strings
   - Should not panic (panic = bug)
   - Should not have unbounded memory growth

OUTPUT FORMAT:
```rust
#[cfg(test)]
mod tests {
    use super::*;
    
    // Unit tests
    #[test]
    fn test_function_name_basic() { ... }
    
    #[test]
    fn test_function_name_edge_cases() { ... }
    
    #[test]
    fn test_function_name_error_cases() { ... }
}

// Property tests (separate file)
#[cfg(test)]
mod proptests {
    use super::*;
    use proptest::prelude::*;
    
    proptest! {
        #[test]
        fn prop_invariant_holds(input in any::<InputType>()) { ... }
    }
}
```
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        rust_code = task.get("rust_code", "")
        original_tests = task.get("original_tests", [])
        public_api = task.get("public_api", [])

        existing_tests_section = ""
        if original_tests:
            existing_tests_section = f"""
EXISTING C TESTS TO PORT:
{chr(10).join(f'```c{chr(10)}{test}{chr(10)}```' for test in original_tests[:5])}
"""

        prompt = f"""{self.SYSTEM_PROMPT}
{existing_tests_section}

PUBLIC API TO TEST:
{chr(10).join(f'- {fn}' for fn in public_api)}

RUST CODE TO TEST:
```rust
{rust_code}
```

Generate a complete test suite. Include:
1. Unit tests for every public function
2. Edge case tests
3. Error path tests
4. At least 2 property tests
5. Fuzz target suggestions
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse generated tests from response."""
        test_code = self._extract_code_block(response, "rust")

        # Count test functions
        test_count = test_code.count("#[test]")
        proptest_count = test_code.count("proptest!")
        
        return {
            "success": True,
            "test_code": test_code,
            "all_passed": True,  # Will be updated after actually running tests
            "test_count": test_count,
            "proptest_count": proptest_count,
            "fuzz_targets": self._extract_fuzz_targets(response),
            "metrics": {
                "unit_tests": test_count,
                "property_tests": proptest_count,
                "coverage_estimate": 0.0,  # Would need actual coverage tool
            },
        }

    def _extract_code_block(self, response: str, language: str) -> str:
        """Extract code block from response."""
        marker = f"```{language}"
        if marker in response:
            start = response.index(marker) + len(marker)
            end = response.index("```", start)
            return response[start:end].strip()
        return response.strip()

    def _extract_fuzz_targets(self, response: str) -> list[str]:
        """Extract fuzz target function names."""
        targets = []
        for line in response.split("\n"):
            if "fuzz_target" in line or "fn fuzz_" in line:
                targets.append(line.strip())
        return targets

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate test coverage."""
        issues = []
        public_api = task.get("public_api", [])
        test_code = output.get("test_code", "")

        # Check that every public function has at least one test
        for fn_name in public_api:
            # Simplistic check - look for function name in test code
            fn_short = fn_name.split("(")[0].strip().split()[-1] if fn_name else ""
            if fn_short and fn_short not in test_code:
                issues.append(f"No test found for public function: {fn_short}")

        if output.get("test_count", 0) == 0:
            issues.append("No tests generated")

        return {"valid": len(issues) == 0, "issues": issues}
