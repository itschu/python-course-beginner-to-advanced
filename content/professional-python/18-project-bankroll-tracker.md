---
title: "Project: a tested bankroll tracker"
summary: Design and build a small, professional library with dataclasses, exact money handling, custom exceptions, class methods, generators and your own test suite, then set it up as a real project on GitHub with CI.
minutes: 150
kind: project
---

You'll build `bankroll`, a small library that records bets, tracks a bankroll and reports performance statistics. It uses everything from this phase: classes and dataclasses, properties, class methods, custom exceptions, generators, type hints and tests.

By the end, you'll also set it up on your own computer as a proper project with pytest, Ruff, mypy and GitHub Actions, and push it to GitHub. It's a portfolio piece, and you'll reuse it to evaluate strategies in Phase 6.

## The design

```text
Bet (frozen dataclass)          one bet: selection, stake in pence, odds, and an optional result
Bankroll (class)                starting balance in pence, a list of bets, and methods to place and settle them
InsufficientFunds (exception)   raised when a stake is bigger than the available balance
```

Three rules make the design robust:

1. **Money is a whole number of pence.** Floats can't store most decimal amounts exactly ([Dataclasses, inheritance and special methods](/learn/professional-python/dataclasses-and-inheritance) shows why), and a bankroll that drifts by a fraction of a penny over 10,000 bets never reconciles. Stakes and balances are `int` pence. Odds are still decimals like 2.5, so a winning bet's profit is rounded to the nearest penny **once**, when it's calculated, by one documented rule.
2. **A `Bet` never changes.** Settling creates a *new* settled `Bet` with `dataclasses.replace`. Immutable values are easy to reason about, and impossible to change by accident.
3. **The balance is calculated, never stored.** The `balance_pence` property works it out from the bets every time it's read, so it can never drift out of sync with them.

## Step 1: The Bet

:::exercise bt-bet The Bet dataclass
Write a frozen dataclass `Bet` with fields `selection: str`, `stake_pence: int`, `odds: float` and `won: bool | None = None` (`None` means not settled yet).

- `__post_init__`: raise `ValueError` if `stake_pence` isn't a positive `int` (a float such as `10.5`, or a `bool`, is not allowed), or if `odds <= 1`.
- property `settled`: `True` if `won` is not `None`.
- property `profit_pence`: if won, `stake_pence * (odds - 1)` rounded to the nearest whole penny with `round()`; `-stake_pence` if lost; `0` if unsettled. Always an `int`.
- method `settle(won: bool) -> Bet`: return a **new** settled Bet using `dataclasses.replace`. Raise `ValueError` if this bet is already settled.

@@starter
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

@@solution
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    def __post_init__(self):
        if isinstance(self.stake_pence, bool) or not isinstance(self.stake_pence, int) or self.stake_pence <= 0:
            raise ValueError(f"stake must be a positive whole number of pence, got {self.stake_pence!r}")
        if self.odds <= 1:
            raise ValueError(f"odds must be greater than 1, got {self.odds}")

    @property
    def settled(self) -> bool:
        return self.won is not None

    @property
    def profit_pence(self) -> int:
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence

    def settle(self, won: bool) -> "Bet":
        if self.settled:
            raise ValueError("bet is already settled")
        return replace(self, won=won)

@@tests
def raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def test_validation():
    """Rejects bad stakes and odds"""
    assert raises(lambda: Bet("A", 0, 2.0))
    assert raises(lambda: Bet("A", -500, 2.0))
    assert raises(lambda: Bet("A", 500, 1.0))

def test_stake_must_be_whole_pence():
    """Stakes in pounds as floats, or True, are rejected"""
    assert raises(lambda: Bet("A", 10.5, 2.0)), "a float stake should raise ValueError"
    assert raises(lambda: Bet("A", True, 2.0)), "True is not a stake"

def test_unsettled():
    """A new bet is unsettled with zero profit"""
    b = Bet("Ashford", 1000, 2.5)
    assert b.settled is False and b.profit_pence == 0

def test_settle_returns_new_bet():
    """settle returns a new Bet and leaves the original unchanged"""
    b = Bet("Ashford", 1000, 2.5)
    won = b.settle(True)
    assert won is not b and won.won is True and b.won is None
    assert won.profit_pence == 1500
    assert b.settle(False).profit_pence == -1000

def test_profit_is_whole_pence():
    """Winning profit is rounded to the nearest penny, as an int"""
    p = Bet("X", 333, 1.91).settle(True).profit_pence
    assert p == 303 and isinstance(p, int), p
    assert Bet("X", 250, 1.83).settle(True).profit_pence == 208

def test_cannot_settle_twice():
    """Settling a settled bet raises ValueError"""
    assert raises(lambda: Bet("A", 1000, 2.0).settle(True).settle(True))

def test_frozen():
    """Bets are immutable"""
    assert raises(lambda: setattr(Bet("A", 100, 2.0), "stake_pence", 500), Exception)

@@hint
Check `isinstance(self.stake_pence, bool)` first: `True` is an `int` in Python. Then `not isinstance(self.stake_pence, int) or self.stake_pence <= 0`.

@@hint
`round(1000 * (2.5 - 1))` is `1500`. `round()` with one argument always returns an `int`.
:::

## Step 2: The Bankroll

:::exercise bt-bankroll The Bankroll class
The `Bet` class from step 1 is included in the starter. Add:

- `class InsufficientFunds(Exception)`: a custom exception.
- `class Bankroll` with `__init__(self, starting_pence: int)`, storing `self.starting_pence` and `self.bets: list[Bet] = []`.
- property `balance_pence`: the starting amount, plus the profit of settled bets, minus the stakes of **unsettled** bets (that money is tied up).
- `place(self, bet: Bet) -> int`: raise `InsufficientFunds` if `bet.stake_pence` is more than the balance; otherwise append the bet and return its index.
- `settle(self, index: int, won: bool) -> None`: replace the bet at `index` with its settled version.
- `__len__`: the number of bets.
- class method `from_rows(cls, starting_pence, rows)`: an alternative constructor. Create a bankroll with `cls(starting_pence)`, then `place` a `Bet(selection, stake_pence, odds)` for each `(selection, stake_pence, odds)` tuple in `rows`, and return it. ([Classes and objects](/learn/professional-python/classes-and-objects) explains class methods.)

@@starter
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    def __post_init__(self):
        if isinstance(self.stake_pence, bool) or not isinstance(self.stake_pence, int) or self.stake_pence <= 0:
            raise ValueError("invalid stake")
        if self.odds <= 1:
            raise ValueError("invalid odds")

    @property
    def settled(self) -> bool:
        return self.won is not None

    @property
    def profit_pence(self) -> int:
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence

    def settle(self, won: bool) -> "Bet":
        if self.settled:
            raise ValueError("already settled")
        return replace(self, won=won)

# Add InsufficientFunds and Bankroll here

@@solution
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    def __post_init__(self):
        if isinstance(self.stake_pence, bool) or not isinstance(self.stake_pence, int) or self.stake_pence <= 0:
            raise ValueError("invalid stake")
        if self.odds <= 1:
            raise ValueError("invalid odds")

    @property
    def settled(self) -> bool:
        return self.won is not None

    @property
    def profit_pence(self) -> int:
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence

    def settle(self, won: bool) -> "Bet":
        if self.settled:
            raise ValueError("already settled")
        return replace(self, won=won)


class InsufficientFunds(Exception):
    """Raised when a stake is larger than the available balance."""


class Bankroll:
    def __init__(self, starting_pence: int):
        self.starting_pence = starting_pence
        self.bets: list[Bet] = []

    @classmethod
    def from_rows(cls, starting_pence: int, rows) -> "Bankroll":
        bankroll = cls(starting_pence)
        for selection, stake_pence, odds in rows:
            bankroll.place(Bet(selection, stake_pence, odds))
        return bankroll

    @property
    def balance_pence(self) -> int:
        settled = sum(b.profit_pence for b in self.bets if b.settled)
        pending = sum(b.stake_pence for b in self.bets if not b.settled)
        return self.starting_pence + settled - pending

    def place(self, bet: Bet) -> int:
        if bet.stake_pence > self.balance_pence:
            raise InsufficientFunds(f"stake {bet.stake_pence}p exceeds balance {self.balance_pence}p")
        self.bets.append(bet)
        return len(self.bets) - 1

    def settle(self, index: int, won: bool) -> None:
        self.bets[index] = self.bets[index].settle(won)

    def __len__(self) -> int:
        return len(self.bets)

@@tests
def test_custom_exception():
    """InsufficientFunds is an Exception subclass"""
    assert issubclass(InsufficientFunds, Exception)

def test_place_ties_up_money():
    """Placing a bet reduces the available balance"""
    br = Bankroll(10_000)
    i = br.place(Bet("A", 3_000, 2.0))
    assert i == 0 and len(br) == 1
    assert br.balance_pence == 7_000

def test_settle_win_and_loss():
    """Settled bets change the balance by their profit"""
    br = Bankroll(10_000)
    a = br.place(Bet("A", 1_000, 3.0))
    b = br.place(Bet("B", 2_000, 2.0))
    br.settle(a, True)
    br.settle(b, False)
    assert br.balance_pence == 10_000 + 2_000 - 2_000

def test_exact_after_many_bets():
    """A thousand small wins add up exactly"""
    br = Bankroll(100_000)
    for _ in range(1_000):
        i = br.place(Bet("X", 10, 1.1))
        br.settle(i, True)
    assert br.balance_pence == 101_000 and isinstance(br.balance_pence, int)

def test_insufficient_funds():
    """Can't stake more than the balance"""
    br = Bankroll(5_000)
    br.place(Bet("A", 4_000, 2.0))
    try:
        br.place(Bet("B", 2_000, 2.0))
    except InsufficientFunds:
        assert len(br) == 1
        return
    raise AssertionError("expected InsufficientFunds")

def test_from_rows():
    """from_rows builds a bankroll and places each bet"""
    br = Bankroll.from_rows(10_000, [("A", 1_000, 2.0), ("B", 500, 3.5)])
    assert len(br) == 2 and br.balance_pence == 8_500
    assert br.bets[1] == Bet("B", 500, 3.5)

def test_from_rows_is_a_classmethod():
    """from_rows on a subclass builds the subclass"""
    class AuditedBankroll(Bankroll):
        pass
    br = AuditedBankroll.from_rows(1_000, [("A", 100, 2.0)])
    assert type(br) is AuditedBankroll

@@hint
`from_rows` needs `@classmethod` and `cls` as its first parameter. Create the bankroll with `cls(starting_pence)` and call its `place` method for each row.
:::

## Step 3: Performance statistics

:::exercise bt-stats Stats and a history generator
Extend the starter (which includes a working `Bet` and `Bankroll`) with these `Bankroll` methods. All of them only consider **settled** bets:

- `history(self)`: a **generator** yielding the balance in pence after each settled bet, starting with the starting amount. (Ignore unsettled bets: this is the realised balance.)
- `roi(self) -> float`: total profit / total staked, or `0.0` if nothing is settled. (A ratio, not money, so a float is right here.)
- `win_rate(self) -> float`: fraction of settled bets that won, or `0.0`.
- `max_drawdown(self) -> int`: the biggest drop in pence from a peak in `history()`. For a history of `10000, 12000, 9000, 11000, 8000`, the peak is 12000 and the lowest point after it is 8000, so the drawdown is `4000`.

@@starter
from dataclasses import dataclass

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    @property
    def settled(self):
        return self.won is not None

    @property
    def profit_pence(self):
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence


class Bankroll:
    def __init__(self, starting_pence):
        self.starting_pence = starting_pence
        self.bets = []

    def add_settled(self, stake_pence, odds, won):
        self.bets.append(Bet("x", stake_pence, odds, won))

    # add history, roi, win_rate and max_drawdown

@@solution
from dataclasses import dataclass

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    @property
    def settled(self):
        return self.won is not None

    @property
    def profit_pence(self):
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence


class Bankroll:
    def __init__(self, starting_pence):
        self.starting_pence = starting_pence
        self.bets = []

    def add_settled(self, stake_pence, odds, won):
        self.bets.append(Bet("x", stake_pence, odds, won))

    def _settled(self):
        return [b for b in self.bets if b.settled]

    def history(self):
        balance = self.starting_pence
        yield balance
        for b in self._settled():
            balance += b.profit_pence
            yield balance

    def roi(self):
        settled = self._settled()
        staked = sum(b.stake_pence for b in settled)
        return sum(b.profit_pence for b in settled) / staked if staked else 0.0

    def win_rate(self):
        settled = self._settled()
        return sum(b.won for b in settled) / len(settled) if settled else 0.0

    def max_drawdown(self):
        peak = None
        worst = 0
        for balance in self.history():
            peak = balance if peak is None else max(peak, balance)
            worst = max(worst, peak - balance)
        return worst

@@tests
import inspect, math

def sample():
    br = Bankroll(10_000)
    br.add_settled(1_000, 3.0, True)     # +2000 -> 12000
    br.add_settled(3_000, 2.0, False)    # -3000 -> 9000
    br.add_settled(2_000, 2.0, True)     # +2000 -> 11000
    br.add_settled(3_000, 1.5, False)    # -3000 -> 8000
    br.bets.append(Bet("pending", 500, 2.0))   # unsettled, ignored
    return br

def test_history():
    """history yields the balance after each settled bet"""
    br = sample()
    assert inspect.isgeneratorfunction(Bankroll.history), "make history a generator with yield"
    assert list(br.history()) == [10_000, 12_000, 9_000, 11_000, 8_000]

def test_roi():
    """ROI is profit / staked over settled bets"""
    assert math.isclose(sample().roi(), -2_000 / 9_000)

def test_win_rate():
    """Win rate over settled bets"""
    assert math.isclose(sample().win_rate(), 0.5)

def test_drawdown():
    """Max drawdown from the 12000 peak to 8000 is 4000"""
    d = sample().max_drawdown()
    assert d == 4_000 and isinstance(d, int), d

def test_empty():
    """An empty bankroll has zero stats"""
    br = Bankroll(5_000)
    assert list(br.history()) == [5_000]
    assert br.roi() == 0.0 and br.win_rate() == 0.0 and br.max_drawdown() == 0

@@hint
For the drawdown, walk through `history()` keeping the highest balance seen so far (`peak`). At each step, `peak - balance` is the current drawdown; keep the largest.
:::

## Step 4: Your own test suite

:::exercise bt-tests Test the Bankroll
A correct `Bet` and `Bankroll` are provided. Write **at least four** tests for them. The checker runs your tests against the correct code and against three broken versions:

1. `balance_pence` forgets to subtract the stakes of unsettled bets,
2. `place` allows a stake bigger than the balance,
3. `settle` treats every bet as won.

Your tests must pass on the correct code and catch all three.

@@starter
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    @property
    def settled(self):
        return self.won is not None

    @property
    def profit_pence(self):
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence


class InsufficientFunds(Exception):
    pass


class Bankroll:
    def __init__(self, starting_pence):
        self.starting_pence = starting_pence
        self.bets = []

    @property
    def balance_pence(self):
        settled = sum(b.profit_pence for b in self.bets if b.settled)
        pending = sum(b.stake_pence for b in self.bets if not b.settled)
        return self.starting_pence + settled - pending

    def place(self, bet):
        if bet.stake_pence > self.balance_pence:
            raise InsufficientFunds()
        self.bets.append(bet)
        return len(self.bets) - 1

    def settle(self, index, won):
        self.bets[index] = replace(self.bets[index], won=won)

# Write your tests below

@@solution
from dataclasses import dataclass, replace

@dataclass(frozen=True)
class Bet:
    selection: str
    stake_pence: int
    odds: float
    won: bool | None = None

    @property
    def settled(self):
        return self.won is not None

    @property
    def profit_pence(self):
        if self.won is None:
            return 0
        return round(self.stake_pence * (self.odds - 1)) if self.won else -self.stake_pence


class InsufficientFunds(Exception):
    pass


class Bankroll:
    def __init__(self, starting_pence):
        self.starting_pence = starting_pence
        self.bets = []

    @property
    def balance_pence(self):
        settled = sum(b.profit_pence for b in self.bets if b.settled)
        pending = sum(b.stake_pence for b in self.bets if not b.settled)
        return self.starting_pence + settled - pending

    def place(self, bet):
        if bet.stake_pence > self.balance_pence:
            raise InsufficientFunds()
        self.bets.append(bet)
        return len(self.bets) - 1

    def settle(self, index, won):
        self.bets[index] = replace(self.bets[index], won=won)


def test_pending_stake_is_tied_up():
    br = Bankroll(10_000)
    br.place(Bet("A", 3_000, 2.0))
    assert br.balance_pence == 7_000

def test_cannot_overstake():
    br = Bankroll(1_000)
    try:
        br.place(Bet("A", 2_000, 2.0))
    except InsufficientFunds:
        return
    assert False, "expected InsufficientFunds"

def test_losing_bet():
    br = Bankroll(10_000)
    i = br.place(Bet("A", 1_000, 2.0))
    br.settle(i, False)
    assert br.balance_pence == 9_000

def test_winning_bet():
    br = Bankroll(10_000)
    i = br.place(Bet("A", 1_000, 3.0))
    br.settle(i, True)
    assert br.balance_pence == 12_000

@@tests
import dataclasses

BetCls = Bet
Correct = Bankroll

class NoPending(Correct):
    @property
    def balance_pence(self):
        return self.starting_pence + sum(b.profit_pence for b in self.bets if b.settled)

class AllowsOverstake(Correct):
    def place(self, bet):
        self.bets.append(bet)
        return len(self.bets) - 1

class AlwaysWins(Correct):
    def settle(self, index, won):
        self.bets[index] = dataclasses.replace(self.bets[index], won=True)

def learner_tests():
    return [f for name, f in globals().items()
            if name.startswith("test_") and callable(f) and getattr(f, "__code__", None)
            and f.__code__.co_filename == "main.py"]

def failures(cls):
    count = 0
    for t in learner_tests():
        t.__globals__["Bankroll"] = cls
        try:
            t()
        except BaseException:
            count += 1
    for t in learner_tests():
        t.__globals__["Bankroll"] = Correct
    return count

def test_enough():
    """At least 4 tests"""
    assert len(learner_tests()) >= 4, f"found {len(learner_tests())}"

def test_correct():
    """Your tests pass on the correct code"""
    assert failures(Correct) == 0

def test_catch_pending():
    """Catches a balance that ignores pending stakes"""
    assert failures(NoPending) > 0, "check the balance after placing (but not settling) a bet"

def test_catch_overstake():
    """Catches place() allowing an oversized stake"""
    assert failures(AllowsOverstake) > 0, "check that staking more than the balance raises InsufficientFunds"

def test_catch_always_wins():
    """Catches settle() that always wins"""
    assert failures(AlwaysWins) > 0, "settle a losing bet and check the balance"
:::

## Step 5: Make it a real project

Now set it up on your computer. This is the part that turns an exercise into a portfolio piece.

```bash
uv init --package bankroll
cd bankroll
uv add --dev pytest ruff mypy pre-commit
```

1. Put `Bet`, `InsufficientFunds` and `Bankroll` in `src/bankroll/core.py`, add type hints throughout, and export them from `src/bankroll/__init__.py`:

```python static
from .core import Bankroll, Bet, InsufficientFunds

__all__ = ["Bankroll", "Bet", "InsufficientFunds"]
```

2. Put your tests in `tests/test_core.py`, importing with `from bankroll import Bankroll, Bet, InsufficientFunds`. Add parametrized tests and use `pytest.raises`.
3. Run `uv run pytest`, `uv run ruff check . && uv run ruff format .` and `uv run mypy src/` until all three are clean.
4. Add the `.pre-commit-config.yaml` and the GitHub Actions workflow from [Project structure, logging and configuration](/learn/professional-python/project-structure-and-tooling), as `.github/workflows/ci.yml`, and run `uv run pre-commit install`.
5. Write a README with a short example of using the library. Then commit, and publish it to GitHub ([Git and working in a team](/learn/professional-python/git-and-teamwork) explains each command):

```bash
git add .
git commit -m "Add bankroll library with tests and CI"
# Create an empty repository called "bankroll" on github.com (no README or licence,
# so its history doesn't conflict with yours), then connect and push:
git remote add origin git@github.com:YOUR-USERNAME/bankroll.git
git push -u origin main
```

   `git@github.com:...` is the SSH address, which needs an SSH key added to your GitHub account; the `https://github.com/...` address works with a personal access token, or after `gh auth login` with the GitHub CLI. Open the repository's **Actions** tab and check that the CI run goes green.

6. Make the next change the way a team would: `git switch -c add-streaks`, commit, `git push -u origin add-streaks`, open a pull request, and merge it once CI passes.

:::tip Stretch goals
- Add a `from_csv(cls, starting_pence, path)` class method that loads bets from a CSV file of `selection,stake_pence,odds` rows, reusing `from_rows`. Open the file with `encoding="utf-8"` and `newline=""`, and test it with pytest's `tmp_path` fixture.
- Add a command-line entry point (`[project.scripts]`) that prints a summary report for a CSV of bets.
- Add `streaks()`, a generator that yields `(result, length)` for each run of wins or losses, using `itertools.groupby`.
- Tag a release: `uv version --bump minor`, commit, `git tag v0.2.0`, `git push origin v0.2.0`.
:::
