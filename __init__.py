"""Hermes directory-plugin entry point."""

from .brainbro_memory.provider import BrainBroMemoryProvider

__all__ = ["BrainBroMemoryProvider"]


def register(ctx):
    """Each Hermes agent receives a fresh, profile-bound provider."""
    ctx.register_memory_provider(BrainBroMemoryProvider())
