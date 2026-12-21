"""BrainBro memory integration."""

__all__ = ["BrainBroMemoryProvider"]


def __getattr__(name):
    if name == "BrainBroMemoryProvider":
        from .provider import BrainBroMemoryProvider

        return BrainBroMemoryProvider
    raise AttributeError(name)


def register(ctx):
    """Register the provider and Desktop RPC from a Git or wheel installation."""
    from .desktop import (
        collections_rpc,
        detail_rpc,
        list_rpc,
        manage_rpc,
        queue_page_rpc,
        retry_sync_rpc,
        revision_rpc,
        revisions_rpc,
        search_rpc,
        stats_rpc,
        status_rpc,
        sync_status_rpc,
    )
    from .provider import BrainBroMemoryProvider

    ctx.register_memory_provider(BrainBroMemoryProvider())
    register_rpc = getattr(ctx, "register_rpc", None)
    if callable(register_rpc):
        register_rpc("desktop.search", search_rpc)
        register_rpc("desktop.status", status_rpc)
        register_rpc("desktop.sync_status", sync_status_rpc)
        register_rpc("desktop.retry_sync", retry_sync_rpc)
        register_rpc("desktop.list", list_rpc)
        register_rpc("desktop.detail", detail_rpc)
        register_rpc("desktop.revisions", revisions_rpc)
        register_rpc("desktop.revision", revision_rpc)
        register_rpc("desktop.stats", stats_rpc)
        register_rpc("desktop.queue_page", queue_page_rpc)
        register_rpc("desktop.collections", collections_rpc)
        register_rpc("desktop.manage", manage_rpc)
