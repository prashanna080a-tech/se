"""
Memory Model Agent - Maps C memory patterns to Rust ownership.

This is arguably the most important agent in the pipeline because
the #1 reason C-to-Rust translations fail is incorrect ownership modeling.

The agent analyzes:
1. Who allocates memory? (owner)
2. Who frees it? (must be the same as owner in Rust)
3. Who borrows it? (shared references &T or mutable &mut T)
4. What's the lifetime? (scope-based or 'static)
5. Is ownership shared? (Arc/Rc needed?)
6. Are there aliasing issues? (multiple &mut would violate Rust rules)

C Memory Pattern → Rust Ownership Model:
┌────────────────────────────────┬─────────────────────────────────────────┐
│ C Pattern                      │ Rust Model                              │
├────────────────────────────────┼─────────────────────────────────────────┤
│ malloc + single owner + free   │ Box<T> (moved, auto-dropped)            │
│ malloc + array + free          │ Vec<T> (resizable, owned)               │
│ Passed to function, not freed  │ &T or &mut T (borrowed)                 │
│ Stored in struct, freed later  │ Owned field (T, not &T)                 │
│ Reference counting (manual)    │ Arc<T> (thread-safe) or Rc<T> (single)  │
│ Global singleton               │ lazy_static! or OnceCell                │
│ Thread-local storage           │ thread_local! macro                     │
│ Stack allocated                │ Local variable (default in Rust)        │
│ Output parameter (T** out)     │ Return value or &mut Option<T>          │
│ Opaque pointer (void*)         │ Box<dyn Trait> or generics              │
└────────────────────────────────┴─────────────────────────────────────────┘
"""

from __future__ import annotations

from typing import Any
from ..base import BaseAgent, AgentContext


class MemoryModelAgent(BaseAgent):
    """
    Analyzes and corrects memory ownership patterns in translated Rust code.
    
    This agent runs AFTER the syntax translator and:
    1. Identifies ownership violations in the initial translation
    2. Adds appropriate lifetime annotations
    3. Replaces incorrect ownership with the right model
    4. Ensures no aliasing violations (&mut T exclusivity)
    5. Minimizes use of Clone (performance concern)
    """

    SYSTEM_PROMPT = """You are a Rust ownership and borrowing expert. You receive Rust code 
that was auto-translated from C. Your job is to fix ownership issues.

COMMON ISSUES TO FIX:

1. MISSING LIFETIMES: References in structs need lifetime parameters
   Bad:  struct Foo { data: &[u8] }
   Good: struct Foo<'a> { data: &'a [u8] }

2. WRONG OWNERSHIP: Passing owned values when borrows suffice
   Bad:  fn process(data: String) → uses but doesn't consume
   Good: fn process(data: &str) → borrows only

3. ALIASING: Multiple mutable references to the same data
   Bad:  Two &mut pointing to same Vec
   Good: Restructure to use indices, or split borrows

4. UNNECESSARY CLONE: Cloning to satisfy borrow checker when restructuring would work
   Bad:  let x = data.clone(); process(&data); use(x);
   Good: Restructure to avoid the need for clone

5. RAW POINTER REMNANTS: Raw pointers (*const T, *mut T) from direct translation
   Bad:  let ptr: *mut Node = get_node();
   Good: let node: &mut Node = get_node_mut();

6. INTERIOR MUTABILITY: Needing mutation through shared reference
   When needed: Use Cell<T>, RefCell<T>, or Mutex<T>
   Prefer: Restructure to use &mut where possible

7. SELF-REFERENTIAL STRUCTS: Struct containing reference to itself
   Solution: Use Pin<Box<T>> or indices instead of references

RULES:
- Minimize unsafe blocks
- Prefer borrowing over owning
- Use lifetimes over 'static where possible
- Arc<Mutex<T>> for shared mutable state across threads
- Don't add Clone derives unless actually needed
- Use Cow<'_, T> for conditionally owned data

Output the corrected Rust code with comments explaining ownership decisions.
"""

    def _build_prompt(self, task: dict[str, Any], context: AgentContext) -> str:
        rust_code = task.get("rust_code", "")
        original_c_patterns = task.get("original_c_patterns", [])

        c_context = ""
        if original_c_patterns:
            c_context = f"""
The original C code used these memory patterns:
{chr(10).join(f'- {p}' for p in original_c_patterns)}
"""

        prompt = f"""{self.SYSTEM_PROMPT}
{c_context}

Analyze and fix the ownership model in this Rust code:

```rust
{rust_code}
```

Fix any ownership issues. Output the corrected Rust code.
Add comments like `// OWNERSHIP: [explanation]` for non-obvious decisions.
"""
        return prompt

    def _parse_response(self, response: str) -> dict[str, Any]:
        """Extract corrected Rust code."""
        rust_code = self._extract_code_block(response, "rust")

        # Count ownership improvements
        ownership_annotations = rust_code.count("// OWNERSHIP:")
        lifetime_params = rust_code.count("<'")
        arc_usage = rust_code.count("Arc<")
        box_usage = rust_code.count("Box<")

        return {
            "success": True,
            "adapted_code": rust_code,
            "ownership_changes": ownership_annotations,
            "metrics": {
                "lifetime_annotations": lifetime_params,
                "arc_usage": arc_usage,
                "box_usage": box_usage,
                "unsafe_blocks": rust_code.count("unsafe"),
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
