"""Chat tool registry; importing this package registers all tools."""

from app.tools import chart as _chart  # noqa: F401
from app.tools import finance as _finance  # noqa: F401
from app.tools import fundamentals as _fundamentals  # noqa: F401
