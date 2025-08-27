from typing import Dict, Any, Optional, List, Tuple
import pandas as pd
import numpy as np
from main.vendor.qtpylib import bollinger_bands, typical_price
import talib.abstract as ta
from main.exchange import Exchange
from main.data.history import load_pair_history
from main.loggers import setup_logging_preconfigured
import logging

logger = logging.getLogger(__name__)

class CommonUtils:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.exchange = Exchange(config)
        self.risk_per_trade = config.get('risk_per_trade', 0.01)  # Default 1% risk
        self.leverage = config.get('leverage', 1.0)
        self.maximum_risk_factor = config.get('maximum_risk_factor', 0.01)
        self.symbol = config.get('stake_currency', 'USDT')

    def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int = 1000) -> pd.DataFrame:
        """
        Fetch OHLCV data using Freqtrade's history module.
        """
        try:
            df = load_pair_history(datadir=self.config.get('datadir'),
                                  timeframe=timeframe,
                                  pair=symbol,
                                  data_format="json")
            if len(df) > limit:
                df = df.iloc[-limit:]
            return df
        except Exception as e:
            logger.error(f"Failed to fetch OHLCV for {symbol}: {e}")
            return pd.DataFrame()

    def fetch_top_n_coins(self, n: int = 10, base: str = 'USDT', market_type: str = 'futures') -> List[str]:
        """
        Fetch top N coins by volume for pairlist.
        """
        try:
            markets = self.exchange.markets
            tickers = self.exchange.get_tickers()
            futures_usdt = {k: v for k, v in tickers.items() if k.endswith(f'/{base}') and markets[k].get('future', False)}
            sorted_symbols = sorted(futures_usdt, key=lambda x: futures_usdt[x].get('baseVolume', 0), reverse=True)
            return sorted_symbols[:n]
        except Exception as e:
            logger.error(f"Failed to fetch top coins: {e}")
            return []

    def calculate_atr(self, df: pd.DataFrame) -> pd.Series:
        return ta.ATR(df, timeperiod=14)

    def detect_pinbar(self, df: pd.DataFrame) -> pd.Series:
        body = abs(df['open'] - df['close'])
        upper_shadow = df['high'] - np.maximum(df['open'], df['close'])
        lower_shadow = np.minimum(df['open'], df['close']) - df['low']
        pinbar_up = (lower_shadow > body * 2) & (upper_shadow < body / 2)
        pinbar_down = (upper_shadow > body * 2) & (lower_shadow < body / 2)
        return pinbar_up.astype(int) - pinbar_down.astype(int)

    def calculate_bollinger_width(self, df: pd.DataFrame) -> pd.Series:
        bollinger = bollinger_bands(typical_price(df), window=20, stds=2)
        return (bollinger['upper'] - bollinger['lower']) / bollinger['mid']

    def calculate_adx(self, df: pd.DataFrame) -> pd.Series:
        return ta.ADX(df, timeperiod=14)

    def calculate_rsi(self, df: pd.DataFrame) -> pd.Series:
        return ta.RSI(df['close'], timeperiod=14)

    def get_account_balance(self) -> float:
        try:
            balance_info = self.exchange.get_balance()
            return balance_info['free'][self.config['stake_currency']]
        except Exception as e:
            logger.error(f"Failed to fetch balance: {e}")
            return 0.0

    def get_position(self, symbol: str) -> Optional[Dict[str, Any]]:
        try:
            positions = self.exchange.get_positions([symbol])
            return next((p for p in positions if float(p['contracts']) > 0), None)
        except Exception as e:
            logger.error(f"Failed to fetch position for {symbol}: {e}")
            return None

    def calculate_ema(self, series: pd.Series, period: int) -> pd.Series:
        return ta.EMA(series, timeperiod=period)

    def calculate_ma(self, series: pd.Series, period: int, ma_type: str) -> pd.Series:
        if ma_type == 'EMA':
            return ta.EMA(series, timeperiod=period)
        elif ma_type == 'SMA':
            return ta.SMA(series, timeperiod=period)
        return pd.Series(np.nan, index=series.index)

    def calculate_tma(self, series: pd.Series, window: int) -> pd.Series:
        weights = np.arange(1, window + 1)
        weights = np.minimum(weights, weights[::-1])
        total_weight = weights.sum()
        tma = series.rolling(window=window).apply(lambda x: np.dot(x, weights) / total_weight, raw=True)
        return pd.Series(tma, index=series.index)

    def calculate_cog(self, series: pd.Series, window: int) -> pd.Series:
        weights = np.arange(1, window + 1)[::-1]
        cog = series.rolling(window=window).apply(lambda x: np.dot(x, weights) / x.sum() if x.sum() != 0 else np.nan, raw=True)
        return pd.Series(cog, index=series.index)

    def calculate_tma_bands(self, series: pd.Series, tma: pd.Series, window: int, deviations: float) -> Tuple[pd.Series, pd.Series]:
        std = series.rolling(window=window).std()
        upper_band = tma + deviations * std
        lower_band = tma - deviations * std
        return upper_band, lower_band

    def calculate_tma_histo(self, series: pd.Series, tma: pd.Series, std: pd.Series, deviations: float) -> pd.Series:
        distance = (series - tma) / std
        histo = np.where(np.abs(distance) > deviations, distance, 0)
        return pd.Series(histo, index=series.index)

    def crossover(self, series1: pd.Series, series2: pd.Series) -> pd.Series:
        return (series1.shift(1) < series2.shift(1)) & (series1 > series2)

    def crossunder(self, series1: pd.Series, series2: pd.Series) -> pd.Series:
        return (series1.shift(1) > series2.shift(1)) & (series1 < series2)

    def calculate_position_size(self, balance: float, entry_price: float, sl_price: float) -> float:
        distance = abs(entry_price - sl_price) / entry_price
        position_value = balance * self.risk_per_trade / distance
        quantity = position_value / entry_price * self.leverage
        return self.exchange.amount_to_precision(self.symbol, quantity)

    def get_position_size(self, account_balance: float, open_price: float, stop_loss_price: float) -> float:
        risk_amount = account_balance * self.maximum_risk_factor
        sl_distance = abs(open_price - stop_loss_price)
        position_size = risk_amount / sl_distance
        market = self.exchange.market(self.symbol)
        lot_step = market['precision']['amount']
        min_lot = market['limits']['amount']['min']
        max_lot = market['limits']['amount']['max']
        position_size = np.floor(position_size / lot_step) * lot_step
        return max(min_lot, min(max_lot, position_size))