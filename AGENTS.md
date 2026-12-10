# Isora development

- Write all repository content in English, including code, comments,
  documentation, and user-facing CLI messages.
- Keep CLI workflows usable by people and automation. The default output
  should explain the result in plain English, and machine consumers use
  the versioned JSON schemas.
- For Python dependency conflicts, see [the coding-agent workflow](docs/agents.md)
  and [CLI reference](docs/cli.md). Ordinary package installation uses pip
  or uv.
- When changing performance-sensitive code, compare equivalent workloads
  and verify that the resolver returns valid pins. Record the measured
  scope and results in [the benchmark notes](docs/benchmarks.md).
