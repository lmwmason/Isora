# Use cases and realistic scope

Classification of dependency problems and what Isora can do about each. The
real-world corpus (`benchmarks/corpus`, 168 reports) contains only reports of pip resolution
conflicts (version-constraint and transitive conflicts), so the other categories below are not
represented in measured data; see `docs/benchmarks.md`.

| Category | What Isora can do | Limit |
|----------|-------------------|-------|
| Version constraint conflict | Detect, explain with a minimal core, propose validated repairs | Needs index access (or offline metadata) |
| Transitive conflict | Provenance chains show which root pulls the clashing package | Same |
| Python version incompatibility | Report `requires-python` mismatches in metadata; matrix verifies empirically | Needs interpreters installed by the user |
| Platform incompatibility | Marker evaluation and missing wheels surface as resolution errors | Resolves for the local platform only |
| Missing dependency | `check` finds unmet requirements in an installed environment | Undeclared imports are deptry's domain |
| Incorrect metadata | Cannot be detected from metadata; `verify` may expose it at import/test time | Not solvable statically |
| Native/ABI incompatibility | `verify` and `matrix` can show it empirically; isolation separates versions | No static prediction |
| Runtime API incompatibility | Only the user's tests can tell; `verify` runs them | Impact reports label this "unknown" |
| Upgrade regressions | `impact` previews the change set; `verify` tests it | Proof is only as good as the tests |
| Plugin ecosystem conflicts | Partition into environments | Process isolation only helps if plugins talk through a narrow API |
| Needs independent environments | `partition` + runtime | Objects cross the boundary by copy or handle, not transparently |

Result labels used throughout Isora reports: **verified** (ran and passed),
**metadata-conflict** (resolver proof), **inferred** (predicted from metadata),
**unknown**, **unsupported**, **infrastructure-failure**.
