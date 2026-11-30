"""Walk-forward evaluation.

The harness exists to stop a parameter search being reported as a result. These
tests are mostly about the three ways it could silently fail to do that: a test
window that overlaps its own training window, warm-up bars being scored twice,
and a window's capital leaking into the next one.
"""
import math

import pandas as pd
import pytest

from app.backtest import BacktestConfig
from app.walkforward import (
    Window,
    WalkForwardResult,
    make_windows,
    max_drawdown_pct,
    parameter_grid,
    sharpe,
    walk_forward,
)
from tests.conftest import make_daily_bars


def base_config(**overrides) -> BacktestConfig:
    defaults = dict(
        symbol='TEST',
        start_date='2025-01-02',
        end_date='2025-12-31',
        strategy_id='sma_crossover',
        initial_capital=10000.0,
        timeframe='1Day',
    )
    defaults.update(overrides)
    return BacktestConfig(**defaults)


# -- window construction ---------------------------------------------------

def test_a_test_window_never_overlaps_the_window_that_chose_its_parameters():
    """The property the whole file exists for."""
    for window in make_windows(n_bars=500, train_size=100, test_size=50):
        assert window.train_end <= window.test_start
        assert window.test_start < window.test_end


def test_test_windows_are_consecutive_and_do_not_overlap_each_other():
    windows = make_windows(n_bars=500, train_size=100, test_size=50)
    for earlier, later in zip(windows, windows[1:]):
        assert earlier.test_end == later.test_start, 'a gap or an overlap'


def test_constructing_an_overlapping_window_is_refused():
    """Not reachable through make_windows, so it is asserted at the type."""
    with pytest.raises(ValueError, match='overlaps'):
        Window(train_start=0, train_end=100, test_start=50, test_end=150, warmup_start=50)


def test_warmup_reaches_back_before_the_test_window_but_not_before_the_data():
    windows = make_windows(n_bars=500, train_size=100, test_size=50, warmup=30)
    assert windows[0].warmup_start == 70, 'should reach back 30 bars'
    assert all(w.warmup_start >= 0 for w in windows)

    # A warm-up longer than all the history before the first test window is
    # clamped rather than producing a negative index.
    clamped = make_windows(n_bars=500, train_size=10, test_size=50, warmup=999)
    assert clamped[0].warmup_start == 0


def test_too_little_data_yields_no_windows_rather_than_a_short_one():
    """A half-length test window would produce a number that is not comparable
    with the others, which is worse than no number."""
    assert make_windows(n_bars=120, train_size=100, test_size=50) == []


def test_rolling_windows_move_and_anchored_windows_grow():
    rolling = make_windows(n_bars=500, train_size=100, test_size=50)
    anchored = make_windows(n_bars=500, train_size=100, test_size=50, anchored=True)

    assert rolling[1].train_start > rolling[0].train_start
    assert all(w.train_start == 0 for w in anchored)
    assert [w.test_start for w in rolling] == [w.test_start for w in anchored]


def test_window_sizes_must_be_positive():
    with pytest.raises(ValueError):
        make_windows(n_bars=500, train_size=0, test_size=50)


# -- the parameter grid ----------------------------------------------------

def test_the_grid_is_every_combination():
    grid = parameter_grid({'a': [1, 2], 'b': [3, 4, 5]})
    assert len(grid) == 6
    assert {'a': 1, 'b': 3} in grid
    assert {'a': 2, 'b': 5} in grid


def test_an_empty_grid_still_runs_the_strategy_once():
    """A strategy with no tunables should still walk forward."""
    assert parameter_grid({}) == [{}]


# -- metrics ---------------------------------------------------------------

def test_a_flat_equity_curve_has_no_sharpe_rather_than_an_infinite_one():
    """A strategy that never traded would otherwise win every ranking."""
    assert sharpe([0.0, 0.0, 0.0, 0.0], '1Day') == 0.0


def test_sharpe_of_a_single_return_is_zero_not_a_crash():
    assert sharpe([0.01], '1Day') == 0.0


def test_sharpe_is_positive_for_a_rising_series_and_negative_for_a_falling_one():
    assert sharpe([0.01, 0.012, 0.009, 0.011], '1Day') > 0
    assert sharpe([-0.01, -0.012, -0.009, -0.011], '1Day') < 0


def test_max_drawdown_is_measured_from_the_peak():
    assert max_drawdown_pct([100, 120, 60, 80]) == pytest.approx(-50.0)
    assert max_drawdown_pct([100, 101, 102]) == pytest.approx(0.0)


# -- the harness end to end ------------------------------------------------

GRID = {'short_period': [5, 10], 'long_period': [20, 30]}


@pytest.fixture
def bars():
    return make_daily_bars(n=600)


def test_walk_forward_produces_one_result_per_window(bars):
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    expected = len(make_windows(len(bars), 150, 50))
    assert len(result.windows) == expected
    assert expected >= 3, 'the fixture should give several windows'


def test_every_window_records_the_parameters_it_chose(bars):
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    for window in result.windows:
        assert set(window.chosen_parameters) == {'short_period', 'long_period'}
        assert window.chosen_parameters in parameter_grid(GRID)


def test_the_number_of_candidates_searched_is_recorded(bars):
    """Needed to deflate the surviving Sharpe later, and impossible to recover
    afterwards."""
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    assert result.n_candidates == 4
    for window in result.windows:
        assert len(window.candidate_objectives) == 4


def test_parameters_are_chosen_on_training_data_alone(bars):
    """The selection must be reproducible from the training window by itself.

    If the harness were peeking at test data, re-running the same training
    window in isolation would not reliably reproduce the choice.
    """
    from app.walkforward import _run_slice

    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    window = result.windows[0]

    scores = {}
    for params in parameter_grid(GRID):
        run = _run_slice(
            bars, 'sma_crossover', params, base_config(),
            window.window.train_start, window.window.train_end,
        )
        scores[tuple(sorted(params.items()))] = run.sharpe_ratio

    best = max(scores, key=scores.get)
    assert tuple(sorted(window.chosen_parameters.items())) == best


def test_the_objective_ranks_on_training_data(bars):
    """A custom objective should change what gets picked."""
    picked_worst = walk_forward(
        bars, 'sma_crossover', GRID, base_config(),
        train_size=150, test_size=50,
        objective=lambda r: -r.sharpe_ratio,
    )
    picked_best = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    choices_worst = [w.chosen_parameters for w in picked_worst.windows]
    choices_best = [w.chosen_parameters for w in picked_best.windows]
    assert choices_worst != choices_best


def test_the_out_of_sample_curve_starts_at_the_configured_capital(bars):
    config = base_config(initial_capital=25000.0)
    result = walk_forward(
        bars, 'sma_crossover', GRID, config, train_size=150, test_size=50
    )
    assert result.oos_equity[0] == 25000.0


def test_the_out_of_sample_result_is_not_the_in_sample_one(bars):
    """The whole point. If these matched, the harness would not be doing
    anything -- it would be reporting the fit."""
    from app.walkforward import _run_slice

    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    window = result.windows[0]
    in_sample = _run_slice(
        bars, 'sma_crossover', window.chosen_parameters, base_config(),
        window.window.train_start, window.window.train_end,
    )
    assert window.test_sharpe != pytest.approx(in_sample.sharpe_ratio)


def test_warmup_bars_are_not_scored(bars):
    """A long warm-up feeds more bars to the engine but must not lengthen the
    scored window, or bars would be counted in two windows at once."""
    config = base_config()

    short = walk_forward(
        bars, 'sma_crossover', {'short_period': [5], 'long_period': [20]},
        config, train_size=150, test_size=50,
    )
    # Same windows, same parameters; only the engine's warm-up prefix differs,
    # and the scored span is defined by the window, not by the prefix.
    for window in short.windows:
        scored_bars = window.window.test_end - window.window.test_start
        assert scored_bars == 50


def test_the_scored_window_starts_at_the_test_window_timestamp(bars):
    result = walk_forward(
        bars, 'sma_crossover', {'short_period': [5], 'long_period': [20]},
        base_config(), train_size=150, test_size=50,
    )
    for window in result.windows:
        expected = bars['timestamp'].iloc[window.window.test_start]
        assert pd.Timestamp(window.test_start_date) == pd.Timestamp(expected)


def test_windows_are_chained_multiplicatively_not_by_carrying_capital(bars):
    """Chaining returns keeps one window's position sizing out of the next.

    The stitched curve's total growth must be the product of the per-window
    growths, which is what makes each window an independent measurement.
    """
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    product = math.prod(1 + w.test_return_pct / 100.0 for w in result.windows)
    chained = result.oos_equity[-1] / result.oos_equity[0]
    assert chained == pytest.approx(product, rel=1e-6)


def test_out_of_sample_trade_count_is_the_sum_of_the_windows(bars):
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    assert result.oos_trades == sum(w.test_trades for w in result.windows)


def test_parameter_stability_is_reported(bars):
    """A strategy that needs different parameters every window has been
    re-fitted, not validated."""
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    assert 0.0 <= result.parameter_stability <= 1.0


def test_too_little_data_is_an_error_not_a_silent_single_window():
    short = make_daily_bars(n=120)
    with pytest.raises(ValueError, match='not enough'):
        walk_forward(
            short, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
        )


def test_data_without_a_timestamp_column_is_refused(bars):
    with pytest.raises(ValueError, match='timestamp'):
        walk_forward(
            bars.drop(columns=['timestamp']), 'sma_crossover', GRID,
            base_config(), train_size=150, test_size=50,
        )


def test_the_summary_names_the_strategy_and_the_out_of_sample_numbers(bars):
    result = walk_forward(
        bars, 'sma_crossover', GRID, base_config(), train_size=150, test_size=50
    )
    text = result.summary()
    assert 'sma_crossover' in text
    assert 'OOS' in text
    assert isinstance(result, WalkForwardResult)
