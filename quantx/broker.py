"""Live brokerage boundary. No live adapter exists, and this module is the only place one may go.

An adapter must satisfy, at minimum: explicit human approval of each order, the paper desk's
limits and kill switch, a strategy that passed validation, and SEBI and exchange rules for retail
algorithmic trading (broker-registered algos, static IP, order tagging).
"""


class LiveTradingDisabled(RuntimeError):
    pass


def place_order(*_args, **_kwargs):
    raise LiveTradingDisabled("Live execution is disabled: QuantX has no broker adapter.")
