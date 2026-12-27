"""Type stubs for the Decky Loader runtime Python module."""

from logging import Logger
from typing import Any

DECKY_HOME: str
DECKY_PLUGIN_SETTINGS_DIR: str
DECKY_PLUGIN_RUNTIME_DIR: str
DECKY_PLUGIN_LOG_DIR: str
DECKY_PLUGIN_DIR: str
DECKY_PLUGIN_NAME: str
DECKY_PLUGIN_VERSION: str
DECKY_PLUGIN_AUTHOR: str
DECKY_USER: str
DECKY_USER_HOME: str

logger: Logger

async def emit(event: str, *args: Any) -> None: ...
