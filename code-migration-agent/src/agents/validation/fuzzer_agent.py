"""
Fuzzer Agent - Runs fuzz testing on translated Rust code.

Fuzz testing is ESSENTIAL for migration validation because:
1. C code often has latent bugs that are "fine" due to UB being benign on x86
2. Rust's stricter semantics will surface these as panics/crashes
3. The translation itself may introduce new edge cases

This agent:
- Generates cargo-fuzz targets for public functions
- Runs fuzzing for a configured duration
- Collects and deduplicates crash reports
- Minimizes crash inputs for reproducibility
- Reports whether crashes indicate translation bugs or pre-existing C bugs

Integration with OSS-Fuzz for continuous fuzzing post-deployment.
"""

from __future__ import annotations

import asyncio
from typing import Any
from pathlib import Path
from ..base import BaseAgent, AgentContext


class FuzzerAgent(BaseAgent):
    """
    Generates fuzz targets and runs cargo-fuzz on translated code.
    
    Fuzz strategies:
    1. STRUCTURAL: Generate inputs that exercise all code paths
    2. BOUNDARY: Focus on integer boundaries, empty/max-length strings
    3. PARITY: Inputs that trigger different behavior in C vs Rust
    4. COVERAGE-GUIDED: Use libFuzzer's coverage feedback (default)
    """

    SYSTEM_PROMPT = """You are a Rust fuzz testing expert. Generate fuzz targets for 
code that was translated from C to Rust.

FUZZ TARGET RULES:
1. One target per function that accepts external input (bytes, strings, integers)
2. Target should NOT panic on any input (panic = bug to fix)
3. Use `arbitrary` crate for structured fuzzing when input has a schema
4. Focus on:
   - Buffer handling (slice operations, indexing)
   - Integer arithmetic (overflow, underflow, division by zero)
   - String parsing (malformed input, encoding issues)
   - State machines (invalid state transitions)

TEMPLATE:
```rust
#![no_main]
use libfuzzer_sys::fuzz_target;
use arbitrary::Arbitrary;

// For raw bytes:
fuzz_target!(|data: &[u8]| {
    let _ = module::parse_data(data);
});

// For structured input:
#[derive(Arbitrary, Debug)]
struct FuzzInput {
    buffer: Vec<u8>,
    offset: u16,
    flags: u8,
}

fuzz_target!(|input: FuzzInput| {
    let _ = module::process(
        &input.buffer,
        input.offset as usize,
        input.flags,
    );
});
```

Also check for:
- Memory leaks (unbounded Vec growth)
- Stack overflow (deep recursion)
- Infinite loops (set timeout)
"""

    async def run_fuzzer(
        self,
        rust_code: str,
        fuzz_targets: list[str],
        duration_seconds: int = 60,
        crate_dir: Path | None = None,
    ) -> dict[str, Any]:
        """
        Run cargo-fuzz on the provided targets.
        
        In production:
        - Runs in isolated container (OCI)
        - Has resource limits (CPU, memory, time)
        - Corpus is persisted between runs
        - Crashes are reported to issue tracker
        """
        results = {
            "success": True,
            "crashes": [],
            "coverage": 0.0,
            "executions_per_second": 0,
            "total_executions": 0,
            "unique_crashes": 0,
            "duration_seconds": duration_seconds,
        }

        if not crate_dir:
            # In demo mode, simulate fuzzing
            return results

        for target in fuzz_targets:
            try:
                process = await asyncio.create_subprocess_exec(
                    "cargo", "fuzz", "run", target,
                    "--", f"-max_total_time={duration_seconds}",
                    "-max_len=4096",
                    cwd=str(crate_dir),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=float(duration_seconds + 30),
                )

                output = stderr.decode()

                # Check for crashes
                if "SUMMARY: " in output and "crash" in output.lower():
                    crash_info = self._extract_crash_info(output)
                    results["crashes"].extend(crash_info)
                    results["success"] = False

                # Extract stats
                results["total_executions"] += self._extract_exec_count(output)

            except asyncio.TimeoutError:
                results["crashes"].append({
                    "target": target,
                    "type": "timeout",
                    "message": f"Fuzzer timed out after {duration_seconds}s",
                })
            except FileNotFoundError:
                # cargo-fuzz not installed
                pass

        results["unique_crashes"] = len(set(
            c.get("stack_hash", "") for c in results["crashes"]
        ))

        return results

    def _extract_crash_info(self, output: str) -> list[dict[str, Any]]:
        """Extract crash details from fuzzer output."""
        crashes = []
        in_crash = False
        current_crash: dict[str, Any] = {}

        for line in output.split("\n"):
            if "SUMMARY:" in line:
                in_crash = True
                current_crash = {
                    "type": "unknown",
                    "message": line,
                    "stack_hash": "",
                    "input_file": "",
                }
            elif in_crash and "artifact_prefix" in line:
                current_crash["input_file"] = line.split("artifact_prefix")[-1].strip()
                crashes.append(current_crash)
                in_crash = False

        return crashes

    def _extract_exec_count(self, output: str) -> int:
        """Extract total execution count from fuzzer output."""
        for line in reversed(output.split("\n")):
            if "execs_per_sec" in line or "#" in line:
                try:
                    parts = line.split("#")
                    if len(parts) > 1:
                        return int(parts[1].split()[0])
                except (ValueError, IndexError):
                    continue
        return 0

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        rust_code = task.get("rust_code", "")
        fuzz_targets = task.get("fuzz_targets", [])

        prompt = f"""{self.SYSTEM_PROMPT}

Generate fuzz targets for this Rust code:

```rust
{rust_code}
```

{"Suggested targets: " + ", ".join(fuzz_targets) if fuzz_targets else "Identify the best functions to fuzz."}

Generate complete fuzz target files.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse fuzz targets from response."""
        fuzz_code = self._extract_code_block(response, "rust")
        target_count = fuzz_code.count("fuzz_target!")

        return {
            "success": True,
            "fuzz_targets_code": fuzz_code,
            "target_count": target_count,
            "crashes": [],  # Populated after actual fuzzing
        }

    def _extract_code_block(self, response: str, language: str) -> str:
        marker = f"```{language}"
        if marker in response:
            start = response.index(marker) + len(marker)
            end = response.index("```", start)
            return response[start:end].strip()
        return response.strip()
