"""Compatibility facade for the interactive terminal interface."""
from .terminal_ui.console import Console, display
from .terminal_ui.checks import runtime_offer, local_ready, show_preflight
from .terminal_ui.session import Session
from .terminal_ui.startup import start

__all__ = ['Console', 'display', 'runtime_offer', 'local_ready', 'show_preflight', 'Session', 'start']
