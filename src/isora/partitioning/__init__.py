"""Automatic dependency partitioning."""

from .partitioner import EXACT_LIMIT, partition
from .plan import EnvironmentSpec, Plan, Separation

__all__ = ["EXACT_LIMIT", "EnvironmentSpec", "Plan", "Separation", "partition"]
