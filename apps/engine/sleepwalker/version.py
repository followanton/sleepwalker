"""Version of the sleepwalker core library."""

__version__ = "0.1.0"


def get_version() -> str:
    """Return the library version."""
    return __version__


def get_engine_version() -> str:
    """Return the version recorded in extraction results."""
    return __version__
