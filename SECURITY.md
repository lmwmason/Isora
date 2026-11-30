# Security

Isora analyzes dependency metadata and, for `verify`, `matrix`, `run` and `Session`, installs packages and runs subprocesses. It is
not a sandbox for untrusted code: virtual environments and subprocesses do not provide security
isolation. Installing packages runs third-party build code.

Current behaviour: analysis commands do not execute project code; subprocesses are launched
with argument lists (never a shell); lockfiles omit credentials and local paths.

Reporting channel: to be set by the repository owner before public release.
