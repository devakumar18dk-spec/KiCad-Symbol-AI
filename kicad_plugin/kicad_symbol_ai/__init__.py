"""KiCad Symbol AI plugin. The pcbnew/wx wrapper is registered only when running inside KiCad."""
try:  # pragma: no cover - needs KiCad
    import pcbnew  # noqa: F401
    from .plugin import KicadSymbolAIPlugin
    KicadSymbolAIPlugin().register()
except ImportError:
    pass
