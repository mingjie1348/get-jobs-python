"""Storage foundation: unified data directory, WAL connections, versioned schema,
repositories and a compatibility surface for the pre-redesign API.
"""
from . import compat, connection, paths, repository, schema

__all__ = ["compat", "connection", "paths", "repository", "schema"]
