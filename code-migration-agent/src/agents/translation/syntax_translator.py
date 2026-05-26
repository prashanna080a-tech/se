"""
Syntax Translator Agent - The core translation engine.

This is the primary agent responsible for converting C code to idiomatic Rust.
It doesn't just do 1:1 syntax mapping — it restructures code to be "Rusty":

C Pattern → Rust Idiom:
- malloc/free → Box::new / Vec / owned types (RAII)
- NULL checks → Option<T> with pattern matching
- Error codes → Result<T, E> with ? operator
- #ifdef PLATFORM → #[cfg(target_os = "...")] 
- typedef struct → struct with impl block
- function pointers → trait objects / closures
- char* strings → String / &str / CString
- arrays + length → slices / Vec
- goto cleanup → drop guards / RAII
- global state → dependency injection / Arc<Mutex<T>>
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


# C-to-Rust idiom mapping table (used in prompts and validation)
IDIOM_MAP = {
    # Memory management
    "malloc(sizeof(T))": "Box::new(T::default())",
    "malloc(n * sizeof(T))": "Vec::with_capacity(n)",
    "calloc(n, sizeof(T))": "vec![T::default(); n]",
    "realloc(ptr, new_size)": "vec.resize(new_size, default)",
    "free(ptr)": "// Automatic via Drop trait",
    
    # String operations
    "char*": "&str or String",
    "strlen(s)": "s.len()",
    "strcmp(a, b)": "a == b",
    "strcpy(dst, src)": "dst = src.to_string()",
    "strcat(dst, src)": "dst.push_str(src)",
    "sprintf(buf, fmt, ...)": "format!(...)",
    
    # Error handling
    "if (ret != 0) return -1": "function()? // Result with ? operator",
    "errno": "std::io::Error::last_os_error()",
    "perror(msg)": "eprintln!(\"{}: {}\", msg, err)",
    
    # Control flow
    "goto cleanup": "// Use Drop trait / scopeguard",
    "switch/case": "match expression",
    "for(i=0; i<n; i++)": "for i in 0..n",
    "while(1)": "loop { }",
    
    # Types
    "int": "i32",
    "unsigned int": "u32",
    "long": "i64",
    "size_t": "usize",
    "uint8_t": "u8",
    "uint16_t": "u16",
    "uint32_t": "u32",
    "uint64_t": "u64",
    "bool": "bool",
    "void": "()",
    "NULL": "None (for Option) or std::ptr::null()",
    
    # Platform
    "#ifdef _WIN32": "#[cfg(target_os = \"windows\")]",
    "#ifdef __linux__": "#[cfg(target_os = \"linux\")]",
    "#ifdef _MSC_VER": "#[cfg(target_env = \"msvc\")]",
    
    # Concurrency
    "pthread_mutex_t": "std::sync::Mutex<T>",
    "pthread_rwlock_t": "std::sync::RwLock<T>",
    "pthread_create": "std::thread::spawn",
    "atomic_int": "std::sync::atomic::AtomicI32",
    "CRITICAL_SECTION": "std::sync::Mutex<T>",
}


class SyntaxTranslatorAgent(BaseAgent):
    """
    Translates C source code to idiomatic Rust.
    
    Translation strategy:
    1. Understand the C code's INTENT (not just syntax)
    2. Map to the most idiomatic Rust equivalent
    3. Preserve semantics while improving safety
    4. Add appropriate error handling
    5. Include documentation comments
    6. Handle #include → use statements
    7. Convert header files to module public interfaces
    
    The agent uses iterative refinement:
    - First pass: structural translation
    - Second pass: idiom application
    - Third pass: compiler error fixing
    """

    SYSTEM_PROMPT = """You are an expert C-to-Rust translator. Your goal is to produce 
IDIOMATIC Rust code, not just syntactically valid translations.

RULES:
1. NEVER use `unsafe` blocks unless absolutely necessary (hardware access, FFI, performance-critical paths)
2. Use Rust's ownership system - no Rc/RefCell unless shared ownership is genuinely needed
3. Prefer &str over String for function parameters
4. Use Result<T, E> for fallible operations, not panics
5. Implement Display, Debug, Clone, PartialEq where appropriate
6. Use iterators instead of manual loops where cleaner
7. Group related functions into impl blocks
8. Convert C header files to Rust module public interfaces (pub items)
9. Add /// documentation comments for public items
10. Use thiserror or anyhow for error types
11. Preserve original comments as documentation
12. Use cfg attributes for platform-specific code

IDIOM CONVERSIONS:
- malloc/free → owned types (Box, Vec, String)
- NULL pointer checks → Option<T> with match/if let
- Error return codes → Result<T, E> with ? operator
- goto cleanup → Drop trait / scopeguard
- typedef struct → struct with impl
- function pointers → trait objects or closures
- char* → &str / String / CString (depending on context)
- #define constants → const or enum
- #define macros → macro_rules! or generic functions

OUTPUT FORMAT:
Produce complete, compilable Rust code. Include:
- Module declarations
- Use statements
- Type definitions
- Function implementations
- Any necessary trait implementations

Mark sections that REQUIRE unsafe with a comment: // SAFETY: [reason]
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        source_code = task.get("source_code", "")
        previous_errors = task.get("previous_errors", [])
        attempt = task.get("attempt", 0)
        unit_context = task.get("context", {})

        # Build context from similar translations (RAG)
        similar_examples = ""
        if context.similar_translations:
            similar_examples = "\n\nSIMILAR TRANSLATIONS FOR REFERENCE:\n"
            for i, example in enumerate(context.similar_translations[:3]):
                similar_examples += f"""
Example {i+1}:
C original:
```c
{example.get('c_code', '')}
```
Rust translation:
```rust
{example.get('rust_code', '')}
```
"""

        # If retrying, include previous errors
        error_context = ""
        if previous_errors and attempt > 0:
            error_context = f"""
PREVIOUS COMPILATION ERRORS (attempt {attempt}):
Fix these errors in your translation:
{chr(10).join(f'- {err}' for err in previous_errors[-10:])}
"""

        prompt = f"""{self.SYSTEM_PROMPT}
{similar_examples}
{error_context}

TARGET CONFIGURATION:
- Rust edition: {unit_context.get('rust_edition', '2024')}
- Available dependencies that are already translated: {unit_context.get('dependencies_translated', [])}

SOURCE CODE TO TRANSLATE:
```c
{source_code}
```

Translate this C code to idiomatic Rust. Output ONLY the Rust code, no explanations.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Extract Rust code from LLM response."""
        # In production: extract code blocks, validate syntax
        rust_code = self._extract_code_block(response, "rust")

        # Identify which C patterns were translated
        c_patterns_found = []
        for c_pattern in IDIOM_MAP:
            if c_pattern.split("(")[0].lower() in response.lower():
                c_patterns_found.append(c_pattern)

        return {
            "success": True,
            "rust_code": rust_code,
            "c_patterns": c_patterns_found,
            "unsafe_block_count": rust_code.count("unsafe {") + rust_code.count("unsafe{"),
            "metrics": {
                "lines_of_rust": len(rust_code.split("\n")),
                "unsafe_blocks": rust_code.count("unsafe"),
            },
        }

    def _extract_code_block(self, response: str, language: str) -> str:
        """Extract a fenced code block from the response."""
        marker = f"```{language}"
        if marker in response:
            start = response.index(marker) + len(marker)
            end = response.index("```", start)
            return response[start:end].strip()
        # If no code fence, assume entire response is code
        return response.strip()

    def _validate_output(self, output: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
        """Validate the translated Rust code."""
        issues = []
        rust_code = output.get("rust_code", "")

        if not rust_code:
            issues.append("No Rust code generated")
            return {"valid": False, "issues": issues}

        # Check for common issues
        if "unsafe" in rust_code and "// SAFETY:" not in rust_code:
            issues.append("Unsafe blocks without SAFETY comments")

        if "unwrap()" in rust_code:
            issues.append("Contains unwrap() - should use proper error handling")

        if "panic!" in rust_code and "unreachable!" not in rust_code:
            issues.append("Contains panic! - should return Result instead")

        # Check that main C constructs have Rust equivalents
        source_code = task.get("source_code", "")
        if "malloc" in source_code and "Box" not in rust_code and "Vec" not in rust_code:
            issues.append("C code has malloc but Rust has no Box/Vec - memory management may be missing")

        return {"valid": len(issues) == 0, "issues": issues}
