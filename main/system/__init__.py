"""system specific and performance tuning"""

from main.system.asyncio_config import asyncio_setup
from main.system.gc_setup import gc_set_threshold
from main.system.version_info import print_version_info


__all__ = ["asyncio_setup", "gc_set_threshold", "print_version_info"]
