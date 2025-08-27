"""
Module to handle data operations for freqtrade
"""

from main.data import converter


# limit what's imported when using `from main.data import *`
__all__ = ["converter"]
