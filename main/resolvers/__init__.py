# flake8: noqa: F401
# isort: off
from main.resolvers.iresolver import IResolver
from main.resolvers.exchange_resolver import ExchangeResolver

# isort: on
# Don't import HyperoptResolver to avoid loading the whole Optimize tree
# from main.resolvers.hyperopt_resolver import HyperOptResolver
from main.resolvers.pairlist_resolver import PairListResolver
from main.resolvers.protection_resolver import ProtectionResolver
from main.resolvers.strategy_resolver import StrategyResolver
