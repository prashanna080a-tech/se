# Code Migration Agent: C → Rust

**AI-powered, production-grade code migration pipeline for converting large C codebases to safe, idiomatic Rust.**

Real-world example: Migrating Microsoft-style C networking/kernel code to Rust with safety guarantees, incremental deployment, and zero downtime.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────┐
│                      CONTROL PLANE (Dashboard)                        │
└──────────────────────────────────────────────────────────────────────┘
                                │
┌──────────────────────────────────────────────────────────────────────┐
│  ORCHESTRATOR: Discovery → Analysis → Translation → Validation → Deploy │
└──────────────────────────────────────────────────────────────────────┘
                                │
        ┌───────────────────────┼───────────────────────┐
        ▼                       ▼                       ▼
┌───────────────┐     ┌───────────────┐     ┌───────────────┐
│   ANALYSIS    │     │  TRANSLATION  │     │  VALIDATION   │
│   AGENTS      │     │    AGENTS     │     │    AGENTS     │
│               │     │               │     │               │
│ • Dependency  │     │ • Syntax      │     │ • Compiler    │
│ • Unsafe      │     │ • Memory      │     │ • Tests       │
│ • Complexity  │     │ • FFI Bridge  │     │ • Fuzzer      │
└───────────────┘     └───────────────┘     └───────────────┘
```

## Quick Start

```bash
# Install dependencies
pip install -e .

# Run migration (dry run)
python main.py --config configs/migration.yaml --dry-run

# Full migration
python main.py --config configs/migration.yaml

# Resume from a specific phase
python main.py --config configs/migration.yaml --resume-from translation
```

## Project Structure

```
code-migration-agent/
├── main.py                      # Entry point
├── configs/
│   └── migration.yaml           # Pipeline configuration
├── src/
│   ├── orchestrator/
│   │   ├── pipeline.py          # Core pipeline engine (5-phase)
│   │   ├── scheduler.py         # Agent pool + task distribution
│   │   └── state_machine.py     # Valid state transitions
│   ├── agents/
│   │   ├── base.py              # Base agent class (LLM integration)
│   │   ├── analysis/
│   │   │   ├── dependency_mapper.py   # #include graph + call graph
│   │   │   ├── unsafe_detector.py     # Unsafe C pattern finder
│   │   │   └── complexity_scorer.py   # Migration difficulty scoring
│   │   ├── translation/
│   │   │   ├── syntax_translator.py   # C→Rust with idiom mapping
│   │   │   ├── memory_model.py        # Ownership/lifetime fixer
│   │   │   └── ffi_bridge.py          # C/Rust interop generator
│   │   └── validation/
│   │       ├── compiler_agent.py      # rustc error analysis
│   │       ├── test_generator.py      # Multi-layer test generation
│   │       └── fuzzer_agent.py        # cargo-fuzz integration
│   ├── models/
│   │   └── types.py             # Core data types
│   └── utils/
│       └── rag.py               # Pattern retrieval (RAG)
├── templates/
│   ├── example_c_input.c        # Example C source
│   └── example_rust_output.rs   # Example Rust translation
└── docs/
    └── ARCHITECTURE.md          # Detailed architecture docs
```

## Pipeline Phases

| Phase | Description | Agents Used |
|-------|-------------|-------------|
| **1. Discovery** | Scan codebase, build file inventory | Directory scanner |
| **2. Analysis** | Dependency mapping, unsafe detection, complexity scoring | 5 analysis agents |
| **3. Translation** | AI-powered C→Rust translation with iterative refinement | 5 translation agents |
| **4. Validation** | Compile, test, fuzz, benchmark, verify safety | 5 validation agents |
| **5. Integration** | Feature-flagged deployment with canary rollout | Deployment agent |

## Key Design Decisions

### Why Multi-Agent (not one monolithic LLM call)?
- **Specialization**: Each agent has a focused system prompt optimized for its task
- **Parallelism**: Independent agents run concurrently
- **Retry granularity**: A failed memory-model fix doesn't restart syntax translation
- **Observability**: Each agent's output is independently verifiable

### Why Incremental (not big-bang)?
- Production can't stop while you translate 30M LOC
- FFI bridges allow C and Rust to coexist
- Each module is independently deployable and rollback-able
- Quick wins (simple modules) ship first, building confidence

### Why RAG (not just prompting)?
- Translation quality improves as more modules succeed
- Consistent patterns across the codebase (same C idiom → same Rust idiom)
- Error fixes are cached — same compiler error gets same fix next time
- Project-specific conventions are learned once, applied everywhere

## C→Rust Transformation Examples

| C Pattern | Rust Equivalent |
|-----------|-----------------|
| `malloc` / `free` | `Box::new` / `Vec` (RAII) |
| Error codes (`-1`, `-2`) | `Result<T, Error>` with `?` |
| `goto cleanup` | Drop trait / scopeguard |
| `#ifdef _WIN32` | `#[cfg(target_os = "windows")]` |
| `void*` | Generics or `dyn Trait` |
| Global `CRITICAL_SECTION` | `Arc<Mutex<T>>` |
| `char*` / `strlen` | `String` / `.len()` |
| Function pointers | Closures or trait objects |

## Configuration

See `configs/migration.yaml` for full configuration including:
- Agent LLM settings (model, temperature, rate limits)
- Quality gates (coverage thresholds, performance limits)
- Infrastructure (message bus, state store, observability)
- Human-in-the-loop settings (review requirements, notifications)

## Production Deployment

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Feature   │────▶│   Canary    │────▶│   Full      │
│    Flag     │     │   (1%)      │     │  Rollout    │
│             │     │             │     │             │
│  Rust OFF   │     │  Monitor    │     │  Rust ON    │
│  C active   │     │  metrics    │     │  C removed  │
└─────────────┘     └─────────────┘     └─────────────┘
                         │
                         ▼ (error rate > threshold)
                    ┌─────────────┐
                    │  Automatic  │
                    │  Rollback   │
                    └─────────────┘
```

## License

MIT
