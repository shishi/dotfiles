---
paths: "**/{.,dot_}claude/**"
---

# Claude Code Configuration Maintenance Guide

When creating or modifying Claude Code configuration files, follow these context-optimization principles.

## Configuration Selection Framework

| Type        | Trigger      | Context Isolation | Startup Loading |
|-------------|--------------|-------------------|-----------------|
| `CLAUDE.md` | Startup      | Shared            | Full content |
| `rules/`    | Startup/Path | Shared            | Full (lazy if paths specified) |
| `skills/`   | Auto/User (no Auto with `disable-model-invocation: true`, no User with `user-invocable: false`) | Shared (Isolated with `context: fork`) | Description only (none with `disable-model-invocation: true`) |
| `agents/`   | Auto/User    | Isolated          | Description only |

## Anti-Patterns to Avoid

1. **Duplicated content**: If multiple skills overlap, consolidate into one
2. **Heavyweight tasks in main context**: Use subagent when trial-and-error would pollute context
3. **User-level path rules leaking**: Path-filtered rules at user level may apply unintentionally (e.g., `*.ts` frontend rules activating in CLI projects). Prefer skills for user-level task-specific guidance

## Best Practices Examples

### Optimizing Startup Context

Note that **Path-specific rules** defer loading until touching files that match the specified glob patterns in `paths:` frontmatter like below.

```yaml
---
paths: "{src,lib}/**/*.ts, tests/**/*.test.ts"
---
```

### Agents vs Skills: Choosing Context Isolation

Both can auto-trigger, but they differ in **context sharing**:

| Aspect | Skills | Agents |
|--------|--------|--------|
| Context | Shared with main conversation (isolated subagent with `context: fork`) | Isolated subprocess |
| Results | Full context visible (only the final result with `context: fork`) | Only final result returned |
| Best for | Deterministic workflows | Exploratory/trial-and-error tasks |

**Use skills when:**
- The workflow is predictable and benefits from shared context
- Intermediate steps inform subsequent decisions in the conversation
- You want the user to see the full process

A skill with `context: fork` also runs in an isolated subagent, so a predictable workflow can stay a skill when it must not clutter the main context.

**Use agents when:**
- The task involves exploration, debugging, or multiple attempts
- Failed attempts would pollute the main context
- The task is heavyweight and the user only needs the final result

Example: A "find files" task that may require trying multiple glob patterns should use an agent—failed searches won't clutter the conversation. A "commit changes" workflow should use a skill—the user benefits from seeing staged files and commit reasoning.
