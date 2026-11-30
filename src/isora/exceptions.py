"""Structured exceptions raised by Isora."""

from __future__ import annotations

from collections.abc import Sequence


class IsoraError(Exception):
    """Base class for every error raised deliberately by Isora."""


class RequirementError(IsoraError, ValueError):
    """A requirement string is not a valid PEP 508 requirement."""


class ResolutionError(IsoraError):
    """Dependency resolution failed.

    Attributes:
        requirements: The requirements that were being resolved.
        details: Raw diagnostic output of the underlying resolver, if any.
    """

    def __init__(self, message: str, requirements: Sequence[str] = (), details: str = "") -> None:
        super().__init__(message)
        self.requirements = tuple(requirements)
        self.details = details


class ResolutionImpossible(ResolutionError):
    """The requirements are well-formed but mutually unsatisfiable (a conflict)."""


class NoMatchingDistribution(ResolutionError):
    """A requirement cannot be satisfied by any available distribution."""


class PythonIncompatible(ResolutionError):
    """A requirement's Requires-Python excludes the target interpreter."""


class PartitionError(IsoraError):
    """A plan is invalid or no valid partition could be produced."""


class EnvironmentCreationError(IsoraError):
    """An isolated environment could not be created or installed."""


class EnvironmentNotFound(IsoraError):
    """A requested environment does not exist in the cache."""


class LockfileError(IsoraError):
    """A lockfile is malformed, has an unsupported schema, or fails validation."""


class ConfigError(IsoraError):
    """Isora configuration is invalid."""


class SerializationError(IsoraError):
    """A value cannot cross the process boundary."""


class WorkerError(IsoraError):
    """Base class for worker process failures."""


class WorkerStartError(WorkerError):
    """A worker process failed to start or complete its handshake."""


class WorkerCrashed(WorkerError):
    """A worker process terminated unexpectedly.

    Attributes:
        returncode: Exit status of the worker, if known.
        stderr_tail: Last lines the worker wrote to its output streams.
    """

    def __init__(self, message: str, returncode: int | None = None, stderr_tail: str = "") -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr_tail = stderr_tail


class WorkerTimeout(WorkerError):
    """A call exceeded its timeout; the worker was terminated."""


class RemoteError(WorkerError):
    """An exception raised in a worker that cannot be recreated on the host.

    Attributes:
        remote_type: Qualified name of the original exception type.
        remote_traceback: Formatted traceback from the worker.
    """

    def __init__(self, remote_type: str, message: str, remote_traceback: str = "") -> None:
        super().__init__(f"{remote_type}: {message}")
        self.remote_type = remote_type
        self.remote_message = message
        self.remote_traceback = remote_traceback


class RemoteTraceback(Exception):
    """Carries a worker's formatted traceback as the ``__cause__`` of a re-raised error."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text

    def __str__(self) -> str:
        return f"\n{self.text}"
