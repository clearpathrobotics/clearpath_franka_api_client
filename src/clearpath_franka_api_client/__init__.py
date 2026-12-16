"""Client for the core Franka Desk REST API."""

from .client import DeskAPIError, DeskProtocolError, FrankaClient

__all__ = ["DeskAPIError", "DeskProtocolError", "FrankaClient"]
