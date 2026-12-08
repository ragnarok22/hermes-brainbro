"""Hermes directory-plugin entry point."""

__all__ = ["BrainBroMemoryProvider"]


def __getattr__(name):
    if name == "BrainBroMemoryProvider":
        from .brainbro_memory.provider import BrainBroMemoryProvider

        return BrainBroMemoryProvider
    raise AttributeError(name)


def register(ctx):
    """Each Hermes agent receives a fresh, profile-bound provider."""
    from .brainbro_memory.desktop import search_rpc
    from .brainbro_memory.provider import BrainBroMemoryProvider

    ctx.register_memory_provider(BrainBroMemoryProvider())
    register_rpc = getattr(ctx, "register_rpc", None)
    if callable(register_rpc):
        register_rpc("desktop.search", search_rpc)
