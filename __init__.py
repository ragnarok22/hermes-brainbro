"""Hermes directory-plugin entry point (imported without host dependencies)."""


def register(ctx):
    """Each Hermes agent receives a fresh, profile-bound provider."""
    from .brainbro_memory.provider import BrainBroMemoryProvider

    ctx.register_memory_provider(BrainBroMemoryProvider())
