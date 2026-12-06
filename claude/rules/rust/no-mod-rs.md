---
paths: "**/mod.rs"
---

# Prefer the modern module file naming convention (Rust 1.31+) over `mod.rs`

* If you created `mod.rs`, rename it to match the module name
* If existing code uses `mod.rs`:
  - **During refactoring tasks**: Apply the modern style
  - **During unrelated changes**: Mention the opportunity but don't change

## Preferred Style

```
src/
├── main.rs
├── foo.rs          # defines module `foo`
└── foo/
    └── bar.rs      # submodule `foo::bar`
```

## Avoid

```
src/
├── main.rs
└── foo/
    ├── mod.rs      # discouraged
    └── bar.rs
```

## Exceptions

- **Large legacy codebases**: Suggest migration incrementally, not all at once
- **User preference**: When explicitly requested to use `mod.rs` style

## Rationale

- Supported on stable since **Rust 1.31** in every edition. The [Rust Reference](https://doc.rust-lang.org/reference/items/modules.html#module-source-filenames) says "rustc 1.30", but 1.30 still rejected it as unstable in the 2015 edition
- Filenames directly indicate module names (clearer navigation)
- No ambiguous "mod.rs" tabs in editors
- Better tooling support (rust-analyzer, IDE search)
