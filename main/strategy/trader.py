from typing import Dict, Any, Optional, List, Tuple
from main.strategy import IStrategy
from main.exchange import Exchange
from main.data.dataprovider import DataProvider
from pandas import DataFrame
from main.persistence import Trade
from main.utils.common_utils import CommonUtils
import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import talib.abstract as ta

logger = logging.getLogger(__name__)

class TraderStrategy(IStrategy):
    """
    Freqtrade strategy integrating Trader logic.
    """
    INTERFACE_VERSION = 3
    minimal_roi = {"0": 0.01}
    stoploss = -0.1
    timeframe = "1m"
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 100

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.common_utils = CommonUtils(config)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        Populate indicators for the strategy.
        """
        # Existing indicators
        dataframe['rsi'] = self.common_utils.calculate_rsi(dataframe)
        dataframe['atr'] = self.common_utils.calculate_atr(dataframe)
        dataframe['pinbar'] = self.common_utils.detect_pinbar(dataframe)
        dataframe['bb_width'] = self.common_utils.calculate_bollinger_width(dataframe)
        dataframe['adx'] = self.common_utils.calculate_adx(dataframe)
        dataframe['ema'] = self.common_utils.calculate_ema(dataframe['close'], 14)
        dataframe['tma'] = self.common_utils.calculate_tma(dataframe['close'], 20)
        dataframe['upper_band'], dataframe['lower_band'] = self.common_utils.calculate_tma_bands(
            dataframe['close'], dataframe['tma'], 20, 2.0
        )
        dataframe['tma_histo'] = self.common_utils.calculate_tma_histo(
            dataframe['close'], dataframe['tma'], dataframe['close'].rolling(20).std(), 2.0
        )

        # New indicators for more filters/checks
        # MACD (Moving Average Convergence Divergence) - For trend momentum
        macd = ta.MACD(dataframe, fastperiod=12, slowperiod=26, signalperiod=9)
        dataframe['macd'] = macd['macd']
        dataframe['macdsignal'] = macd['macdsignal']
        dataframe['macdhist'] = macd['macdhist']

        # Stochastic Oscillator - For overbought/oversold conditions
        stoch = ta.STOCH(dataframe, fastk_period=14, slowk_period=3, slowd_period=3)
        dataframe['slowk'] = stoch['slowk']
        dataframe['slowd'] = stoch['slowd']

        # CCI (Commodity Channel Index) - For momentum extremes
        dataframe['cci'] = ta.CCI(dataframe, timeperiod=20)

        # Parabolic SAR - For trailing stops and trend reversals
        dataframe['sar'] = ta.SAR(dataframe, acceleration=0.015, maximum=0.15)

        # OBV (On-Balance Volume) - For volume confirmation
        dataframe['obv'] = ta.OBV(dataframe['close'], dataframe['volume'])

        return dataframe

    def populate_entry_signal(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        Generate entry signals based on original on_bar logic.
        Example: Expanded with new indicators for more filters (e.g., MACD crossover + Stochastic < 20).
        """
        conditions_buy = (
            (dataframe['rsi'] < 30) &
            (dataframe['pinbar'] == 1) &
            (self.common_utils.crossover(dataframe['close'], dataframe['lower_band'])) &
            # New filters: MACD crossover and Stochastic oversold
            (self.common_utils.crossover(dataframe['macd'], dataframe['macdsignal'])) &
            (dataframe['slowk'] < 20)
        )
        dataframe.loc[conditions_buy, 'buy'] = 1
        return dataframe

    def populate_exit_signal(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        Generate exit signals based on original on_bar logic.
        Example: Expanded with new indicators (e.g., CCI > 100 + Parabolic SAR reversal).
        """
        conditions_sell = (
            (dataframe['rsi'] > 70) &
            (dataframe['pinbar'] == -1) &
            (self.common_utils.crossunder(dataframe['close'], dataframe['upper_band'])) &
            # New filters: CCI overbought and Parabolic SAR reversal
            (dataframe['cci'] > 100) &
            (dataframe['close'] < dataframe['sar'])
        )
        dataframe.loc[conditions_sell, 'sell'] = 1
        return dataframe

    def custom_stake_amount(self, pair: str, current_price: float, proposed_stake: float,
                           proposed_leverage: float, **kwargs) -> float:
        """
        Calculate position size based on risk.
        """
        balance = self.common_utils.get_account_balance()
        sl_price = current_price * (1 - self.stoploss)
        return self.common_utils.get_position_size(balance, current_price, sl_price)

class MultiStrategyTrader:
    """
    Manages multiple strategies for Freqtrade.
    """
    def __init__(self, config: Dict[str, Any], strategies: List[Tuple[IStrategy, float]]):
        self.config = config
        self.strategies = strategies
        self.exchange = Exchange(config)
        self.dp = DataProvider(config)

    def run(self):
        """
        Run multi-strategy logic by combining signals.
        """
        # Freqtrade handles multi-strategy via composite patterns or pairlists
        # This is a placeholder to aggregate signals from multiple strategies
        pass

class MultiExchangeTrader:
    """
    Manages multi-symbol trading with dynamic pairlists.
    """
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.common_utils = CommonUtils(config)
        self.scheduler = AsyncIOScheduler()

    def fetch_top_coins_job(self):
        """
        Update pairlist with top N coins.
        """
        top_symbols = self.common_utils.fetch_top_n_coins(n=self.config.get('top_n_coins', 10))
        # Update pairlist in config or via pairlist manager
        self.config['exchange']['pair_whitelist'] = top_symbols
        logger.info(f"Updated pairlist: {top_symbols}")

    def start(self):
        """
        Start scheduler for dynamic pairlist updates.
        """
        self.scheduler.add_job(self.fetch_top_coins_job, 'cron', hour=0)
        self.scheduler.start()

    def run(self):
        """
        Initialize trading for configured pairs.
        """
        # Freqtrade handles pair iteration; this sets up the pairlist
        self.fetch_top_coins_job()