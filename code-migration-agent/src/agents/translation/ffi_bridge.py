"""
FFI Bridge Agent - Generates C/Rust interop code for incremental migration.

In a real Microsoft-scale migration, you CANNOT translate everything at once.
You need the C and Rust code to coexist and communicate during the transition.

This agent generates:
1. Rust `extern "C"` functions that expose Rust code to C callers
2. Rust `extern "C" { }` blocks to call into remaining C code
3. C header files for the Rust library
4. Safe Rust wrapper types around C pointers
5. Conversion functions between C types and Rust types

Example: Windows kernel module migration
┌─────────────────────┐     FFI Bridge      ┌─────────────────────┐
│   Existing C Code   │◀───────────────────▶│  New Rust Module    │
│   (still in prod)   │     extern "C"       │  (replacing C)      │
└─────────────────────┘                      └─────────────────────┘

The FFI bridge ensures:
- Zero-copy where possible (pointer sharing across boundary)
- Type safety (CString ↔ *const c_char conversions)
- Error propagation (Rust Result → C error codes)
- Memory ownership clarity (who allocates, who frees)
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


class FFIBridgeAgent(BaseAgent):
    """
    Generates FFI bridge code for C/Rust interoperability.
    
    For each translated module, produces:
    1. bridge.rs - Rust FFI exports (extern "C" fn)
    2. bridge.h - C header for calling Rust code
    3. bindings.rs - Rust declarations for calling remaining C code
    4. Conversion utilities (CStr ↔ &str, error codes ↔ Result)
    """

    SYSTEM_PROMPT = """You are a Rust FFI expert. Generate safe interop code between C and Rust.

REQUIREMENTS:
1. All extern "C" functions must be `unsafe` and handle panics (catch_unwind)
2. Use `#[no_mangle]` for functions callable from C
3. Convert Rust types to C-compatible types at the boundary:
   - String/&str → *const c_char (via CString)
   - Vec<T> → *mut T + length (via into_raw_parts or manual)
   - Result<T, E> → error code (0 = success) + out parameter
   - Option<T> → nullable pointer
   - bool → c_int (C89 compatibility)
4. Generate corresponding C header (.h) with proper types
5. Add ownership comments: who allocates, who frees
6. Use `Box::from_raw` / `Box::into_raw` for heap objects crossing FFI boundary
7. Never expose Rust generics or traits directly - wrap in opaque pointer

PATTERNS:

// Rust side: expose to C
#[no_mangle]
pub unsafe extern "C" fn module_create() -> *mut Module {
    let module = Box::new(Module::new());
    Box::into_raw(module)  // Caller must call module_destroy
}

#[no_mangle]  
pub unsafe extern "C" fn module_destroy(ptr: *mut Module) {
    if !ptr.is_null() {
        drop(Box::from_raw(ptr));  // Takes back ownership and drops
    }
}

// C header side:
// typedef struct Module Module;  // Opaque type
// Module* module_create(void);
// void module_destroy(Module* ptr);

OUTPUT: Generate both the .rs and .h files.
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        rust_code = task.get("rust_code", "")
        c_headers = task.get("c_headers", [])
        public_api = task.get("public_api", [])

        prompt = f"""{self.SYSTEM_PROMPT}

The following Rust module needs an FFI bridge to be callable from existing C code:

```rust
{rust_code}
```

Original C headers that define the interface:
{chr(10).join(f'- {h}' for h in c_headers)}

Public API functions that need FFI wrappers:
{chr(10).join(f'- {fn}' for fn in public_api)}

Generate:
1. A Rust file (bridge.rs) with extern "C" exports
2. A C header file (bridge.h) with the corresponding declarations
3. Any necessary type conversion utilities

The bridge must maintain the SAME API contract as the original C code
so existing callers don't need to change.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Parse bridge code from response."""
        # Extract both Rust and C code blocks
        bridge_rs = self._extract_code_block(response, "rust")
        bridge_h = self._extract_code_block(response, "c")

        return {
            "success": True,
            "bridge_code": bridge_rs,
            "bridge_header": bridge_h,
            "metrics": {
                "extern_functions": bridge_rs.count('extern "C"'),
                "no_mangle_count": bridge_rs.count("#[no_mangle]"),
                "unsafe_blocks": bridge_rs.count("unsafe"),
            },
        }

    def _extract_code_block(self, response: str, language: str) -> str:
        """Extract a fenced code block."""
        marker = f"```{language}"
        if marker in response:
            start = response.index(marker) + len(marker)
            end = response.index("```", start)
            return response[start:end].strip()
        return ""

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate FFI bridge correctness."""
        issues = []
        bridge_code = output.get("bridge_code", "")
        
        # Every extern "C" function should have #[no_mangle]
        extern_count = bridge_code.count('extern "C"')
        no_mangle_count = bridge_code.count("#[no_mangle]")
        if extern_count > no_mangle_count:
            issues.append("Some extern \"C\" functions missing #[no_mangle]")

        # Check for panic safety
        if "catch_unwind" not in bridge_code and extern_count > 0:
            issues.append("FFI functions should use catch_unwind to prevent panics crossing FFI boundary")

        # Check for null pointer handling
        public_api = task.get("public_api", [])
        if public_api and "is_null" not in bridge_code and "NonNull" not in bridge_code:
            issues.append("FFI functions receiving pointers should check for null")

        return {"valid": len(issues) == 0, "issues": issues}
