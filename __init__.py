"""Hermes directory-plugin entry point."""

__all__ = ["BrainBroMemoryProvider"]


def __getattr__(name):
    if name == "BrainBroMemoryProvider":
        from .brainbro_memory import BrainBroMemoryProvider

        return BrainBroMemoryProvider
    raise AttributeError(name)


def register(ctx):
    from .brainbro_memory import register as register_brainbro

    register_brainbro(ctx)
