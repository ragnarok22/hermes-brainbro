"""BrainBro memory integration."""

__all__ = ["BrainBroMemoryProvider"]


def __getattr__(name):
    if name == "BrainBroMemoryProvider":
        from .provider import BrainBroMemoryProvider

        return BrainBroMemoryProvider
    raise AttributeError(name)


def register(ctx):
    """Register the provider and Desktop RPC from a Git or wheel installation."""
    from .desktop import search_rpc
    from .provider import BrainBroMemoryProvider

    ctx.register_memory_provider(BrainBroMemoryProvider())
    register_rpc = getattr(ctx, "register_rpc", None)
    if callable(register_rpc):
        register_rpc("desktop.search", search_rpc)
