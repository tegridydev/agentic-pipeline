"""Compatibility entry point for the local Studio HTTP service."""
from .studio.assets import ASSETS, ASSET_FILES, MAX_BODY
from .studio.handler import Handler
from .studio.server import StudioServer, launch
from .studio.service import StudioService

__all__ = ['ASSETS', 'ASSET_FILES', 'MAX_BODY', 'Handler', 'StudioServer', 'StudioService', 'launch']
