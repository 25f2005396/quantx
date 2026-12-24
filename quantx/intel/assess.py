"""One format and one set of rules for every verdict. The words mean:

BUY       a rule tested here, after costs, with a score that luck rarely reaches, and enough history
HOLD      already owned, nothing measured says to leave
An option action (BUY CALL, IRON CONDOR and so on) needs the same evidence as BUY, and a loss that is limited.

WATCH     worth researching; the evidence does not support acting
SELL      owned, and it breaks a limit the owner set or the thesis has failed
AVOID     a measured reason against it
NO-TRADE  the evidence is missing, too short or negative

`ruling` decides from evidence alone. No forecast, headline or opinion can raise a verdict.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..scanner import MIN_T

OPTION_ACTIONS = ("BUY CALL", "BUY PUT", "SELL CALL", "SELL PUT", "BULL CALL SPREAD", "BEAR PUT SPREAD", "IRON CONDOR", "IRON BUTTERFLY")
ACTIONS = ("BUY", "HOLD", "SELL", "WATCH", "AVOID", "NO-TRADE", *OPTION_ACTIONS)
MIN_BLOCKS = 12


@dataclass
class Assessment:
    asset: str
    instrument: str
    horizon: str
    action: str
    summary: str
    support: list[str] = field(default_factory=list)
    against: list[str] = field(default_factory=list)
    scenarios: dict = field(default_factory=dict)     # label -> return, taken from past outcomes or option prices
    uncertainty: str = ""
    costs: str = ""
    entry_exit: str = ""
    invalid_if: str = ""
    stamps: list[dict] = field(default_factory=list)

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise ValueError(f"unknown action {self.action}")
        if any(s["status"] == "stale" for s in self.stamps) and self.action in ("BUY", *OPTION_ACTIONS):
            self.action = "NO-TRADE"
            self.against.insert(0, "The data behind this is stale.")

    def dict(self) -> dict:
        return asdict(self)


def ruling(net_edge: float | None, score: float | None, blocks: int) -> tuple[str, str]:
    """Verdict for a tested trading rule: its mean result after costs, and its score against luck."""
    if net_edge is None or score is None or score != score or blocks < MIN_BLOCKS:
        return "NO-TRADE", "Too little history to judge."
    if net_edge <= 0:
        return "NO-TRADE", "It lost money after costs."
    if score < MIN_T:
        return "NO-TRADE", f"It made money after costs, but that could be luck (score {score:.1f}; acting needs {MIN_T:g})."
    return "BUY", f"It made money after costs by more than luck explains (score {score:.1f})."
