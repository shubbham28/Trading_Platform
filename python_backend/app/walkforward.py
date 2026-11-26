"""Walk-forward evaluation.

The problem this exists for: every number any of the eight strategies has
produced so far comes from fitting and measuring on the same bars. A parameter
grid searched over one period and reported on that same period measures how well
the search worked, not whether the strategy has an edge. With eight strategies
and a few dozen parameter sets each, something will always look good.

So: split the tape into consecutive (train, test) windows, pick parameters on
train, and measure only on test. The test windows are stitched into a single
out-of-sample curve, and that curve is the only thing anyone is allowed to quote.

Three properties this file is careful about, because getting any of them wrong
silently reproduces the problem it is meant to solve:

1. **A test window is strictly after the train window that chose its
   parameters.** No selection ever sees a bar it is later scored on.
2. **Warm-up bars come from before the test window and are not scored.** A
   strategy needs history before its indicators mean anything, so each test run
   is fed a prefix of earlier bars -- but trades and equity from that prefix are
   discarded, or the same bars would be counted in two windows.
3. **Windows are chained multiplicatively, not by carrying capital.** Each
   window is run from the same starting capital and contributes its *return*.
   Carrying capital across would let one window's position sizing distort the
   next, which is a property of the harness rather than of the strategy.

What this does not do: it does not tell you whether a surviving strategy's
Sharpe is real. Selecting the best of N candidates inflates the winner's Sharpe
even out of sample, and correcting for that is the Deflated Sharpe Ratio -- the
next step, and `n_candidates` is recorded here so it can be computed without
re-running anything.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

import pandas as pd

from app.backtest import BacktestConfig, BacktestEngine, periods_per_year
from strategies import get_strategy


@dataclass(frozen=True)
class Window:
    """Index ranges into the bar frame. Ends are exclusive.

    `warmup_start` <= `test_start`: the bars in between are fed to the engine so
    indicators are warm, and discarded when scoring.
    """
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    warmup_start: int

    def __post_init__(self) -> None:
        if self.train_end > self.test_start:
            raise ValueError(
                f'train window [{self.train_start}:{self.train_end}) overlaps '
                f'test window [{self.test_start}:{self.test_end}) -- '
                'parameters would be chosen on bars they are scored on'
            )
        if self.warmup_start > self.test_start:
            raise ValueError('warmup_start must not be after test_start')


def make_windows(
    n_bars: int,
    train_size: int,
    test_size: int,
    warmup: int = 0,
    anchored: bool = False,
) -> List[Window]:
    """Consecutive train/test splits over `n_bars` bars.

    `anchored` grows the training window from bar 0 each step instead of rolling
    a fixed-length one forward. Rolling is the default because a strategy whose
    parameters need the last two years is a different claim from one whose
    parameters need all history, and rolling is the weaker, more honest claim.

    Returns an empty list when the data cannot fit even one split, rather than
    inventing a short window -- a half-length test window would quietly produce
    a number that is not comparable with the others.
    """
    if train_size <= 0 or test_size <= 0:
        raise ValueError('train_size and test_size must be positive')

    windows: List[Window] = []
    train_start = 0
    while True:
        train_end = train_start + train_size
        test_start = train_end
        test_end = test_start + test_size
        if test_end > n_bars:
            break
        windows.append(
            Window(
                train_start=0 if anchored else train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
                # Warm-up reaches back before the test window, but never before
                # the start of the data.
                warmup_start=max(0, test_start - warmup),
            )
        )
        train_start += test_size
    return windows


def parameter_grid(grid: Dict[str, Sequence[Any]]) -> List[Dict[str, Any]]:
    """Every combination of the supplied parameter values.

    An empty grid yields one empty parameter set -- "run the strategy as
    configured" -- rather than nothing, so a strategy with no tunables still
    walks forward.
    """
    if not grid:
        return [{}]
    keys = list(grid)
    return [dict(zip(keys, values)) for values in itertools.product(*(grid[k] for k in keys))]


def _run_slice(
    df: pd.DataFrame,
    strategy_id: str,
    parameters: Dict[str, Any],
    base: BacktestConfig,
    start: int,
    end: int,
) -> Any:
    """One backtest over `df[start:end]`."""
    window_df = df.iloc[start:end].reset_index(drop=True)
    config = base.model_copy(
        update={
            'strategy_id': strategy_id,
            'parameters': parameters,
            'start_date': str(window_df['timestamp'].iloc[0]),
            'end_date': str(window_df['timestamp'].iloc[-1]),
        }
    )
    strategy = get_strategy(strategy_id, parameters)
    return BacktestEngine(config, strategy).run(window_df)


def _equity_after(result: Any, cutoff: Any) -> List[Dict[str, Any]]:
    """The equity curve from `cutoff` onward.

    This is how warm-up bars are excluded from scoring: the engine ran over them
    so the indicators are warm, and everything before the test window's first
    timestamp is dropped here.
    """
    points = [
        point for point in result.equity_curve
        if pd.Timestamp(point['timestamp']) >= pd.Timestamp(cutoff)
    ]
    return points


def _returns(equity: Sequence[float]) -> List[float]:
    return [
        equity[i] / equity[i - 1] - 1.0
        for i in range(1, len(equity))
        if equity[i - 1] > 0
    ]


def sharpe(returns: Sequence[float], timeframe: str) -> float:
    """Annualised Sharpe of a return series, zero risk-free rate.

    Returns 0.0 rather than infinity for a constant series: a strategy that
    never traded has no Sharpe, and reporting `inf` makes it the best candidate
    in any ranking.
    """
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    variance = sum((r - mean) ** 2 for r in returns) / (n - 1)
    if variance <= 0:
        return 0.0
    return (mean / math.sqrt(variance)) * math.sqrt(periods_per_year(timeframe))


def max_drawdown_pct(equity: Sequence[float]) -> float:
    peak = float('-inf')
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst * 100.0


@dataclass
class WindowResult:
    window: Window
    train_start_date: str
    train_end_date: str
    test_start_date: str
    test_end_date: str
    chosen_parameters: Dict[str, Any]
    train_objective: float
    test_return_pct: float
    test_sharpe: float
    test_trades: int
    # Every candidate's in-sample score, kept so a later deflation step can see
    # how wide the search was rather than being told.
    candidate_objectives: List[float] = field(default_factory=list)


@dataclass
class WalkForwardResult:
    strategy_id: str
    symbol: str
    timeframe: str
    windows: List[WindowResult]
    oos_equity: List[float]
    oos_return_pct: float
    oos_sharpe: float
    oos_max_drawdown_pct: float
    oos_trades: int
    n_candidates: int
    parameter_stability: float

    def summary(self) -> str:
        return (
            f'{self.strategy_id} on {self.symbol} ({self.timeframe}): '
            f'{len(self.windows)} windows, OOS return {self.oos_return_pct:.2f}%, '
            f'OOS Sharpe {self.oos_sharpe:.2f}, '
            f'max DD {self.oos_max_drawdown_pct:.2f}%, '
            f'{self.oos_trades} trades, '
            f'parameter stability {self.parameter_stability:.0%}'
        )


def _objective_sharpe(result: Any) -> float:
    return float(result.sharpe_ratio)


def walk_forward(
    df: pd.DataFrame,
    strategy_id: str,
    grid: Dict[str, Sequence[Any]],
    config: BacktestConfig,
    train_size: int,
    test_size: int,
    anchored: bool = False,
    objective: Callable[[Any], float] = _objective_sharpe,
) -> WalkForwardResult:
    """Choose parameters on each training window, score on the next test window.

    `objective` ranks candidates on the *training* window only. It defaults to
    Sharpe; total return is a poor default because the grid will reliably find
    the one parameter set that caught a single large move.
    """
    if 'timestamp' not in df.columns:
        raise ValueError("walk-forward data must have a 'timestamp' column")

    df = df.reset_index(drop=True)
    candidates = parameter_grid(grid)
    warmup = get_strategy(strategy_id, candidates[0]).warmup_bars()

    windows = make_windows(len(df), train_size, test_size, warmup, anchored)
    if not windows:
        raise ValueError(
            f'{len(df)} bars is not enough for one {train_size}+{test_size} '
            'split. Shorten the windows or lengthen the data.'
        )

    results: List[WindowResult] = []
    # Equity is chained across windows as a product of per-window growth, so the
    # curve reads as one continuous out-of-sample track record.
    oos_equity: List[float] = [config.initial_capital]
    total_trades = 0

    for window in windows:
        scores: List[float] = []
        best_params: Dict[str, Any] = candidates[0]
        best_score = float('-inf')

        for params in candidates:
            train_result = _run_slice(
                df, strategy_id, params, config, window.train_start, window.train_end
            )
            score = objective(train_result)
            scores.append(score)
            if score > best_score:
                best_score, best_params = score, params

        test_result = _run_slice(
            df, strategy_id, best_params, config, window.warmup_start, window.test_end
        )

        test_cutoff = df['timestamp'].iloc[window.test_start]
        scored_points = _equity_after(test_result, test_cutoff)
        scored_equity = [float(p['equity']) for p in scored_points]

        if len(scored_equity) >= 2 and scored_equity[0] > 0:
            growth = [value / scored_equity[0] for value in scored_equity[1:]]
            base = oos_equity[-1]
            oos_equity.extend(base * g for g in growth)
            window_return_pct = (scored_equity[-1] / scored_equity[0] - 1.0) * 100.0
            window_sharpe = sharpe(_returns(scored_equity), config.timeframe)
        else:
            window_return_pct = 0.0
            window_sharpe = 0.0

        # Only trades opened inside the scored window count. A trade carried in
        # from the warm-up prefix belongs to no window and is dropped.
        window_trades = sum(
            1 for trade in test_result.trades
            if pd.Timestamp(trade.get('entry_time', trade.get('timestamp')))
            >= pd.Timestamp(test_cutoff)
        )
        total_trades += window_trades

        results.append(
            WindowResult(
                window=window,
                train_start_date=str(df['timestamp'].iloc[window.train_start]),
                train_end_date=str(df['timestamp'].iloc[window.train_end - 1]),
                test_start_date=str(df['timestamp'].iloc[window.test_start]),
                test_end_date=str(df['timestamp'].iloc[window.test_end - 1]),
                chosen_parameters=best_params,
                train_objective=best_score,
                test_return_pct=window_return_pct,
                test_sharpe=window_sharpe,
                test_trades=window_trades,
                candidate_objectives=scores,
            )
        )

    chosen = [tuple(sorted(r.chosen_parameters.items())) for r in results]
    # How often the search landed on the same parameters twice in a row. A
    # strategy that needs different parameters every window has not been
    # validated; it has been re-fitted, and the OOS number is the only thing
    # standing between that and a live order.
    stability = (
        sum(1 for a, b in zip(chosen, chosen[1:]) if a == b) / (len(chosen) - 1)
        if len(chosen) > 1 else 1.0
    )

    return WalkForwardResult(
        strategy_id=strategy_id,
        symbol=config.symbol,
        timeframe=config.timeframe,
        windows=results,
        oos_equity=oos_equity,
        oos_return_pct=(oos_equity[-1] / oos_equity[0] - 1.0) * 100.0,
        oos_sharpe=sharpe(_returns(oos_equity), config.timeframe),
        oos_max_drawdown_pct=max_drawdown_pct(oos_equity),
        oos_trades=total_trades,
        n_candidates=len(candidates),
        parameter_stability=stability,
    )
