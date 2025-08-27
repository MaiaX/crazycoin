from typing import Dict, List
import logging
import sys
from datetime import timedelta

import numpy as np
from cachetools import TTLCache
from pandas import DataFrame

from main.constants import ListPairsWithTimeframes
from main.exceptions import OperationalException
from main.exchange.exchange_types import Tickers
from main.misc import plural
from main.plugins.pairlist.IPairList import IPairList, PairlistParameter, SupportsBacktesting
from main.util import dt_floor_day, dt_now, dt_ts
from main.utils.common_utils import CommonUtils

class TopVolumePairList(IPairList):
    def __init__(self, exchange, pairlistmanager, config, pairlistconfig: Dict, pairlist_pos: int) -> None:
        super().__init__(exchange, pairlistmanager, config, pairlistconfig, pairlist_pos)
        self._common_utils = CommonUtils(config)
        self._top_n = self._config.get('top_n_coins', 10)
        self.refresh_period = self._pairlistconfig.get('refresh_period', 1800)

    def short_desc(self) -> str:
        return f"{self.name} - top {self._top_n} volume pairs."

    def gen_pairlist(self, tickers: Dict) -> List[str]:
        try:
            top_symbols = self._common_utils.fetch_top_n_coins(n=self._top_n)
            if not top_symbols:
                raise OperationalException("No pairs found in TopVolumePairList.")
            self.log_once(f"TopVolumePairList updated with {len(top_symbols)} pairs: {top_symbols}", self._log.info)
            return top_symbols
        except Exception as e:
            raise OperationalException(f"Error generating pairlist: {str(e)}") from e