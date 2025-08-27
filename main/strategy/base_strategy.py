from typing import Dict, Any, Optional
from main.strategy import IStrategy, Trade
from main.configuration import Configuration
from main.util.common_utils import CommonUtils  # Your custom utils
from pandas import DataFrame
import talib.abstract as ta
import numpy as np
import pandas as pd
import logging
import datetime

from main.strategy import (
    BooleanParameter,
    CategoricalParameter,
    DecimalParameter,
    IntParameter,
    RealParameter,
)

logger = logging.getLogger(__name__)

class BaseRiskStrategy(IStrategy):
    """
    Base strategy with advanced risk management from MultiVARDivergence_new.
    Inherit from this for all strategies to enable default risk features.
    """

    INTERFACE_VERSION = 3
    can_short = True
    max_leverage = 50  # Max leverage (exchange max overrides this)

    # Hyperoptable risk params (from the provided strategy)
    risk_pct = IntParameter(0, 100, default=2, space="buy")
    risk_mode = CategoricalParameter(["scale_leverage", "scale_stake"], default="scale_leverage", space="buy")
    stop_mode = CategoricalParameter(["fixed", "atr", "structure", "hybrid"], default="atr", space="protection")
    atr_period = IntParameter(7, 50, default=14, space="protection")
    atr_mult = RealParameter(0.5, 5.0, default=2.0, decimals=2, space="protection")
    structure_lookback = IntParameter(5, 50, default=20, space="protection")
    structure_buffer_pc = RealParameter(0.001, 0.05, default=0.005, decimals=4, space="protection")
    min_stop_pc = RealParameter(0.001, 0.10, default=0.005, decimals=4, space="protection")
    max_stop_pc = RealParameter(0.005, 0.30, default=0.05, decimals=4, space="protection")
    base_stop_pc = RealParameter(0.001, 0.10, default=0.02, decimals=4, space="protection")

    # Trailing stop (optional, but included for completeness)
    trailing_stop = True
    trailing_only_offset_is_reached = True
    trailing_stop_positive = 0.01
    trailing_stop_positive_offset = 0.02

    # Internal state
    leverage_val = 1.0
    _pending: dict = {}

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.common_utils = CommonUtils(config)  # Integrate your utils for TMA/COG/ATR

    def _account_equity(self) -> float:
        """Get account equity in stake currency."""
        try:
            return float(self.wallets.get_total(self.stake_currency))
        except Exception:
            return 0.0

    def _planned_stop_pct(self, df: Optional[DataFrame] = None, i: Optional[int] = None, side: str = 'long') -> float:
        """Dynamic planned stop % using fixed / ATR / structure / hybrid. Improved with TMA from CommonUtils."""
        mode = self.stop_mode.value

        # Local helper for structure stop
        def _structure_stop_pc(_df: DataFrame, _i: int, _side: str) -> float:
            lb = int(self.structure_lookback.value)
            buf = float(self.structure_buffer_pc.value)
            _i0 = max(0, _i - lb)
            px = float(_df['close'].iat[_i])
            if _side == 'short':
                swing = float(_df['high'].iloc[_i0:_i+1].max())
                stop_price = swing * (1.0 + buf)
            else:
                swing = float(_df['low'].iloc[_i0:_i+1].min())
                stop_price = swing * (1.0 - buf)
            return abs(stop_price / px - 1.0)

        # If fixed or no context, use configured base stop
        if mode == 'fixed' or df is None or i is None:
            return float(self.base_stop_pc.value)

        comps = []
        # ATR component (using CommonUtils ATR)
        if mode in ('atr', 'hybrid'):
            atr_val = self.common_utils.calculate_atr(df).iloc[i]
            price = float(df['close'].iloc[i])
            mult = float(self.atr_mult.value)
            s_atr = (atr_val / price) * mult
            comps.append(s_atr)
        # Structure component
        if mode in ('structure', 'hybrid'):
            s_struct = _structure_stop_pc(df, i, side)
            comps.append(s_struct)
        # Optional: Add TMA from CommonUtils for hybrid
        if mode == 'hybrid':
            tma = self.common_utils.calculate_tma(df['close'], 20).iloc[i]
            std = df['close'].rolling(20).std().iloc[i]
            histo = self.common_utils.calculate_tma_histo(df['close'], pd.Series(tma, index=df.index), std, 2.0).iloc[i]
            # Adjust stop based on TMA histogram (e.g., widen if high volatility)
            if abs(histo) > 2.0:
                comps.append(comps[-1] * 1.2)  # Example: Scale by TMA histo volatility

        if not comps:
            s = float(self.base_stop_pc.value)
        else:
            s = comps[0] if mode != 'hybrid' else float(np.median(comps))

        mn = float(self.min_stop_pc.value)
        mx = float(self.max_stop_pc.value)
        return float(np.clip(s, mn, mx))

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: float, max_stake: float, **kwargs) -> float:
        equity = self._account_equity()
        risk = self.risk_pct.value / 100.0
        try:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            i = len(df) - 1
            s_pct = self._planned_stop_pct(df, i, 'long')
        except Exception:
            s_pct = self._planned_stop_pct()
        target_notional = equity * risk / s_pct

        chosen = proposed_stake
        if self.risk_mode.value == "scale_stake":
            stake_for_maxL = target_notional / self.max_leverage
            chosen = np.clip(stake_for_maxL, min_stake, max_stake)

        self._pending[pair] = {"stake": chosen, "target_notional": target_notional, "ts": current_time}
        return chosen

    def leverage(self, pair: str, current_time: datetime, current_rate: float,
                 proposed_leverage: float, max_leverage: float, entry_tag: Optional[str], side: str,
                 **kwargs) -> float:
        info = self._pending.get(pair, {})
        stake = info.get("stake", 0.0)
        if stake <= 0:
            stake = self.config.get("stake_amount", 0)

        equity = self._account_equity()
        risk = self.risk_pct.value / 100.0
        try:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            i = len(df) - 1
            s_pct = self._planned_stop_pct(df, i, side)
        except Exception:
            s_pct = self._planned_stop_pct()
        target_notional = info.get("target_notional", equity * risk / s_pct)

        L = target_notional / stake if stake > 0 else proposed_leverage
        L = np.clip(L, 1.0, min(max_leverage, self.max_leverage))
        self.leverage_val = L
        return L

    def custom_stoploss(self, pair: str, trade: Trade, current_time: datetime,
                        current_rate: float, current_profit: float, after_fill: bool,
                        **kwargs) -> float | None:
        """Override for dynamic exits if needed."""
        try:
            df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            i = len(df) - 1
            side_str = 'short' if trade.is_short else 'long'
            s = self._planned_stop_pct(df, i, side_str)
        except Exception:
            s = float(self.base_stop_pc.value)
        return -float(s)

    # Placeholder for divergence logic (add your specific indicators/signals in child strategies)
    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Child strategies can extend this
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Child strategies override this
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Child strategies override this
        return dataframe