"""Daily bars from the research cache, integrity checks and the calendar-aligned panel.

The cache is written by `npm run ml:bars` (scripts/ml-bars.ts): one JSON file per symbol in the format of
`npm run evaluate` plus the symbol's split events (load_bars refuses a file without them), each naming the symbol it
holds. Nothing here talks to a data provider.
"""

from __future__ import annotations

import hashlib
import json
import numbers
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "investseek" / "research-bars"


@dataclass(frozen=True)
class Bars:
    """One symbol's completed daily bars on its own sessions, oldest first."""

    symbol: str
    dates: np.ndarray  # datetime64[D], strictly increasing
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray  # split-adjusted, as Yahoo serves it: it embeds every split up to the download, later ones too
    adj_close: np.ndarray  # dividend- and split-adjusted
    volume: np.ndarray  # shares, split-adjusted; NaN where Yahoo has none
    # Yahoo's close with its listed splits undone: `close` multiplied back by every listed split that took effect
    # after the session; without splits it is `close` itself. That is the close as it traded, unless Yahoo scaled the
    # history for an event it lists no split for (some spin-offs: check_integrity lists those symbols).
    raw_close: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.raw_close is None:
            object.__setattr__(self, "raw_close", self.close)

    def __len__(self) -> int:
        return int(self.dates.size)

    @property
    def adj_open(self) -> np.ndarray:
        """The open scaled by the bar's adjustment factor, so open-to-close returns include dividends."""
        return self.open * (self.adj_close / self.close)

    def take(self, keep: np.ndarray) -> Bars:
        """The sessions a mask or an index array selects, every series alike."""
        return Bars(self.symbol, *(getattr(self, name)[keep] for name in SERIES))


#: The per-session arrays of Bars, in the order of its fields.
SERIES = ("dates", "open", "high", "low", "close", "adj_close", "volume", "raw_close")


def as_traded_factor(dates: np.ndarray, splits: list[dict] | None) -> np.ndarray:
    """What undoes the listed splits in a split-adjusted price: per session, the product of numerator / denominator
    over the splits that took effect after it. The result is the price as it traded wherever the listed splits are
    Yahoo's only adjustment of the close.

    `splits` are the cache's events ({t, numerator, denominator}, t the UTC midnight of the first session that traded
    at the new price). A 4-for-1 split multiplies every earlier price by 4; the session it is dated on and the ones
    after it are left alone, and an event dated on a day without a bar counts for every session before it. Splits
    after the last bar still count: the downloaded prices are adjusted for them.
    """
    factor = np.ones(dates.size)
    for split in splits or []:
        numerator, denominator = split.get("numerator"), split.get("denominator")
        usable = all(isinstance(x, numbers.Real) and not isinstance(x, bool) and np.isfinite(x) and x > 0 for x in (numerator, denominator))
        if not usable:
            raise ValueError(f"A split with a ratio of {numerator}:{denominator} cannot be applied.")
        day = np.datetime64(int(split["t"]), "ms").astype("datetime64[D]")
        factor[dates < day] *= float(numerator) / float(denominator)
    return factor


def parse_bars(symbol: str, rows: list[dict], to: np.datetime64 | None = None, splits: list[dict] | None = None) -> Bars:
    """Bars from cache rows ({t, o, h, l, c, adjClose, v}): valid rows in session order, the last row winning when a
    session repeats (as cleanDailyBars in lib/evaluation.ts), cut at `to` so later data can never reach a result.
    `splits` are the symbol's split events; they give the close as it traded (see as_traded_factor), and they are not
    cut at `to`, because the prices in the rows are adjusted for every one of them."""
    t = np.array([row["t"] for row in rows], dtype="int64")
    cols = {key: np.array([row.get(key) if row.get(key) is not None else np.nan for row in rows], dtype=float) for key in ("o", "h", "l", "c", "adjClose", "v")}
    dates = t.astype("datetime64[ms]").astype("datetime64[D]")
    keep = np.isfinite(cols["c"]) & (cols["c"] > 0) & np.isfinite(cols["o"]) & np.isfinite(cols["h"]) & np.isfinite(cols["l"])
    if to is not None:
        keep &= dates <= to
    order = np.argsort(dates[keep], kind="stable")
    dates = dates[keep][order]
    cols = {key: values[keep][order] for key, values in cols.items()}
    # Keep the last row of a repeated session.
    last = np.ones(dates.size, dtype=bool)
    last[:-1] = dates[1:] != dates[:-1]
    dates = dates[last]
    cols = {key: values[last] for key, values in cols.items()}
    adj = np.where(np.isfinite(cols["adjClose"]) & (cols["adjClose"] > 0), cols["adjClose"], cols["c"])
    volume = np.where(np.isfinite(cols["v"]) & (cols["v"] > 0), cols["v"], np.nan)
    return Bars(symbol, dates, cols["o"], cols["h"], cols["l"], cols["c"], adj, volume, cols["c"] * as_traded_factor(dates, splits))


def load_bars(cache_dir: Path, symbol: str, to: np.datetime64 | None = None) -> Bars:
    """One symbol from the cache. Raises when the file is missing, names another symbol, or was written before the
    cache stored split events: without them the price as it traded is unknown, and guessing "no splits" would bring
    the look-ahead of the split-adjusted close back."""
    path = Path(cache_dir) / f"{symbol}.json"
    with path.open(encoding="utf-8") as handle:
        file = json.load(handle)
    if file.get("symbol") != symbol:
        raise ValueError(f"{path} holds {file.get('symbol')!r}, not {symbol!r}.")
    if not isinstance(file.get("splits"), list):
        raise ValueError(f"{path} has no split events. Download it again with `npm run ml:bars`.")
    return parse_bars(symbol, file["bars"], to, file["splits"])


@dataclass(frozen=True)
class Constituent:
    symbol: str
    name: str
    sector: str
    date_added: np.datetime64


def load_universe(path: Path) -> tuple[list[Constituent], dict]:
    """The constituent list written by `npm run ml:universe`, with its provenance (source, retrievedAt, count)."""
    with Path(path).open(encoding="utf-8") as handle:
        file = json.load(handle)
    rows = [
        Constituent(row["symbol"], row["name"], row["sector"], np.datetime64(row["dateAdded"] or "1900-01-01", "D"))
        for row in file["constituents"]
    ]
    return rows, {key: file.get(key) for key in ("source", "license", "retrievedAt", "count")}


@dataclass
class Panel:
    """The universe on the market's calendar.

    `pos[k, i]` is the index of session k in stock i's own bars (-1 when it has no bar that day); the calendar-aligned
    price arrays hold NaN there. Features are computed on a stock's own sessions and labels on the calendar, exactly
    as lib/factors.ts and lib/research.ts do.
    """

    dates: np.ndarray  # (T,) the market's sessions
    symbols: list[str]
    names: list[str]
    sectors: np.ndarray  # (N,)
    date_added: np.ndarray  # (N,) datetime64[D]
    bars: list[Bars]
    pos: np.ndarray  # (T, N) int32
    adj_close: np.ndarray  # (T, N)
    adj_open: np.ndarray  # (T, N)
    close: np.ndarray  # (T, N) split-adjusted
    raw_close: np.ndarray  # (T, N) the close with the listed splits undone: as traded on the day (see Bars.raw_close)
    market: Bars
    extra: dict[str, Bars]

    @property
    def n_sessions(self) -> int:
        return int(self.dates.size)

    @property
    def n_stocks(self) -> int:
        return len(self.symbols)

    def index_of(self, date: str | np.datetime64) -> int:
        """First calendar index on or after `date`."""
        return int(np.searchsorted(self.dates, np.datetime64(date, "D"), side="left"))

    def last_index_on_or_before(self, date: str | np.datetime64) -> int:
        return int(np.searchsorted(self.dates, np.datetime64(date, "D"), side="right")) - 1


def align(bars: Bars, dates: np.ndarray) -> np.ndarray:
    """Index of each calendar date in the symbol's own sessions, -1 where it has no bar."""
    idx = np.searchsorted(bars.dates, dates)
    idx = np.where(idx < bars.dates.size, idx, bars.dates.size - 1) if bars.dates.size else np.zeros(dates.size, dtype=int)
    hit = (bars.dates[idx] == dates) if bars.dates.size else np.zeros(dates.size, dtype=bool)
    return np.where(hit, idx, -1).astype("int32")


def on_calendar(values: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """A symbol's own-session values placed on the calendar (NaN without a bar)."""
    out = np.full(pos.size, np.nan)
    hit = pos >= 0
    out[hit] = values[pos[hit]]
    return out


def assemble_panel(constituents: list[Constituent], bars: dict[str, Bars], *, market: Bars, extra: dict[str, Bars], data_from: str) -> Panel:
    """Aligns the constituents' bars to the market's sessions from `data_from` on."""
    start = np.datetime64(data_from, "D")
    market = market.take(market.dates >= start)
    if len(market) == 0:
        raise ValueError(f"No bars for the market benchmark {market.symbol}.")
    dates = market.dates
    series = [bars[row.symbol] for row in constituents]
    n = len(constituents)
    pos = np.full((dates.size, n), -1, dtype="int32")
    adj_close = np.full((dates.size, n), np.nan)
    adj_open = np.full((dates.size, n), np.nan)
    close = np.full((dates.size, n), np.nan)
    raw_close = np.full((dates.size, n), np.nan)
    for i, one in enumerate(series):
        p = align(one, dates)
        pos[:, i] = p
        adj_close[:, i] = on_calendar(one.adj_close, p)
        adj_open[:, i] = on_calendar(one.adj_open, p)
        close[:, i] = on_calendar(one.close, p)
        raw_close[:, i] = on_calendar(one.raw_close, p)
    return Panel(
        dates=dates,
        symbols=[row.symbol for row in constituents],
        names=[row.name for row in constituents],
        sectors=np.array([row.sector for row in constituents]),
        date_added=np.array([row.date_added for row in constituents], dtype="datetime64[D]"),
        bars=series,
        pos=pos,
        adj_close=adj_close,
        adj_open=adj_open,
        close=close,
        raw_close=raw_close,
        market=market,
        extra=extra,
    )


def build_panel(constituents: list[Constituent], cache_dir: Path, *, market: str, extra: list[str], data_from: str, data_to: str) -> Panel:
    """Loads every constituent from the cache, cut at `data_to`, and aligns it to the market's sessions from
    `data_from` on. The extra funds keep their full history (they are benchmarks, never features)."""
    to = np.datetime64(data_to, "D")
    start = np.datetime64(data_from, "D")

    def from_start(bars: Bars) -> Bars:
        return bars.take(bars.dates >= start)

    return assemble_panel(
        constituents,
        {row.symbol: from_start(load_bars(cache_dir, row.symbol, to)) for row in constituents},
        market=load_bars(cache_dir, market, to),
        extra={symbol: load_bars(cache_dir, symbol, to) for symbol in extra},
        data_from=data_from,
    )


def data_hash(panel: Panel) -> str:
    """Twelve hex digits of a SHA-256 over every bar the research can read (dates, open, high, low, close, adjusted
    close, volume and the close with the listed splits undone, which carries the split events, of each stock, the
    market and the extra funds). It tells two downloads apart; it is not a security measure."""
    digest = hashlib.sha256()
    series = sorted([*panel.bars, panel.market, *panel.extra.values()], key=lambda b: b.symbol)
    for bars in series:
        digest.update(bars.symbol.encode())
        digest.update(bars.dates.astype("int64").tobytes())
        for values in (bars.open, bars.high, bars.low, bars.close, bars.adj_close, np.nan_to_num(bars.volume, nan=-1.0), bars.raw_close):
            digest.update(np.ascontiguousarray(values, dtype="<f8").tobytes())
    return digest.hexdigest()[:12]


# ---------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------

#: The first session on which every US exchange quoted in cents (Nasdaq finished on 2001-04-09).
DECIMAL_PRICES_FROM = np.datetime64("2001-04-10", "D")
#: More closes than this off the cent and half-cent grid mean a scaled history, not stray sub-cent prints.
OFF_GRID_SESSIONS = 20


@dataclass
class IntegrityReport:
    problems: list[str]
    warnings: list[str]
    stats: dict

    @property
    def ok(self) -> bool:
        return not self.problems


def check_integrity(
    panel: Panel,
    *,
    share_class_pairs: list[list[str]] | None = None,
    tail: int = 250,
    correlation_window: int = 500,
    near_duplicate: float = 0.995,
    max_gap_share: float = 0.02,
    extreme_return: float = 0.75,
) -> IntegrityReport:
    """Checks that would have caught the corrupted files of the notebooks this package replaces.

    Problems stop a run; warnings are reported. The checks:
      - every symbol's bars end on the market's last session (a stale or failed download otherwise mixes in);
      - no two symbols share the same recent closes (one ticker's prices stored under another name);
      - no two symbols' daily returns correlate above `near_duplicate`, except the share-class pairs declared in the
        config (two listings of one company);
      - a symbol misses at most `max_gap_share` of the market's sessions between its first and last bar;
      - highs and lows bracket the open and the close;
      - daily adjusted returns beyond `extreme_return` are listed;
      - split events on which the split-adjusted close moves the way prices left as traded would (a 4-for-1 split
        takes those to a quarter) are listed: the prices are then not adjusted for an event the list holds, and the
        as-traded close is wrong before it. The move has to match the ratio within half of it and be beyond 30%, so
        a fall on the day of a reverse split (a company broken up on that day) is left alone, an event with a ratio
        within 1.3 either way (a 5-for-4 stock dividend) is counted and never listed here, and a split on a day the
        close really moved by about its ratio is listed and needs a look by hand;
      - symbols whose closes, with the listed splits undone, are off the cent grid on more than
        `OFF_GRID_SESSIONS` sessions since decimal prices are listed: their history is scaled by something the split
        list does not hold. Yahoo divides some histories for a spin-off without listing an event, and prices left
        unadjusted for a small listed event look the same. The as-traded close is off by that factor there, which
        matters to the price floor only for a stock near it (the warning gives each symbol's lowest such close).
    """
    problems: list[str] = []
    warnings: list[str] = []
    last = panel.dates[-1]
    symbols = panel.symbols

    stale = [bars.symbol for bars in [*panel.bars, *panel.extra.values()] if len(bars) == 0 or bars.dates[-1] != last]
    if stale:
        problems.append(f"Bars do not end on the market's last session ({last}) for {', '.join(stale)}.")

    # Identical recent closes under two names.
    seen: dict[bytes, str] = {}
    for bars in panel.bars:
        if len(bars) < tail:
            continue
        key = hashlib.sha256(np.round(bars.close[-tail:], 6).tobytes() + bars.dates[-tail:].astype("int64").tobytes()).digest()
        if key in seen:
            problems.append(f"{bars.symbol} and {seen[key]} hold the same last {tail} closes.")
        seen[key] = bars.symbol

    # Near-duplicate return series.
    window = panel.adj_close[-(correlation_window + 1) :]
    returns = window[1:] / window[:-1] - 1
    full = np.isfinite(returns).all(axis=0)
    r = returns[:, full]
    names = [symbol for symbol, ok in zip(symbols, full) if ok]
    declared = {frozenset(pair) for pair in (share_class_pairs or [])}
    found: set[frozenset] = set()
    if r.shape[1] >= 2:
        corr = np.corrcoef(r, rowvar=False)
        upper = np.triu_indices_from(corr, k=1)
        for a, b in zip(*upper):
            if corr[a, b] > near_duplicate:
                pair = frozenset((names[a], names[b]))
                found.add(pair)
                if pair not in declared:
                    problems.append(f"{names[a]} and {names[b]} move as one series (correlation {corr[a, b]:.4f}) and are not a declared share-class pair.")

    # Sessions missing between a symbol's first and last bar.
    gap_shares: dict[str, float] = {}
    for i, bars in enumerate(panel.bars):
        if len(bars) == 0:
            continue
        first = int(np.searchsorted(panel.dates, bars.dates[0]))
        span = panel.dates.size - first
        if span <= 0:
            continue
        missing = int((panel.pos[first:, i] < 0).sum())
        if missing:
            gap_shares[bars.symbol] = missing / span
    bad_gaps = {symbol: share for symbol, share in gap_shares.items() if share > max_gap_share}
    if bad_gaps:
        problems.append("Sessions missing: " + ", ".join(f"{symbol} {share:.1%}" for symbol, share in sorted(bad_gaps.items())))

    # OHLC consistency and extreme returns.
    rows = 0
    inconsistent = 0
    extremes: list[tuple[str, str, float]] = []
    split_events = 0
    split_symbols = 0
    unadjusted: list[tuple[str, str, float]] = []
    off_grid: list[dict] = []
    for bars in panel.bars:
        rows += len(bars)
        tolerance = 1e-6 * bars.close
        inconsistent += int(((bars.low > np.minimum(bars.open, bars.close) + tolerance) | (bars.high < np.maximum(bars.open, bars.close) - tolerance)).sum())
        if len(bars) > 1:
            change = bars.adj_close[1:] / bars.adj_close[:-1] - 1
            for k in np.flatnonzero(np.abs(change) > extreme_return):
                extremes.append((bars.symbol, str(bars.dates[k + 1]), float(change[k])))
            # Where the as-traded factor steps, a split took effect on the next session.
            factor = bars.raw_close / bars.close
            steps = np.flatnonzero(~np.isclose(factor[1:], factor[:-1], rtol=1e-9, atol=0.0))
            if steps.size:
                split_symbols += 1
                split_events += int(steps.size)
                # Prices left as traded move by the inverse of the ratio on that session, adjusted ones do not.
                expected = -np.log(factor[steps] / factor[steps + 1])
                move = np.log(bars.close[steps + 1] / bars.close[steps])
                as_unadjusted = (np.abs(move - expected) <= 0.5 * np.abs(expected)) & (np.abs(move) > np.log(1.3))
                for k in steps[as_unadjusted]:
                    unadjusted.append((bars.symbol, str(bars.dates[k + 1]), float(factor[k] / factor[k + 1])))
        # Since decimal prices a close is a whole cent, now and then half a cent. The tolerance grows with the price
        # because Yahoo stores six decimals in single precision and the split factor multiplies that rounding.
        decimal = bars.dates >= DECIMAL_PRICES_FROM
        half_cents = bars.raw_close[decimal] * 200
        off = np.abs(half_cents - np.round(half_cents)) > np.maximum(0.04, 8e-7 * half_cents)
        if int(off.sum()) > OFF_GRID_SESSIONS:
            off_grid.append({"symbol": bars.symbol, "sessions": int(off.sum()), "to": str(bars.dates[decimal][off][-1]), "lowest": float(bars.raw_close[decimal][off].min())})
    if rows and inconsistent / rows > 0.01:
        problems.append(f"{inconsistent} of {rows} bars have a high or low that does not bracket the open and close.")
    if extremes:
        shown = ", ".join(f"{symbol} {date} {change:+.0%}" for symbol, date, change in extremes[:12])
        warnings.append(f"{len(extremes)} daily moves beyond {extreme_return:.0%}: {shown}{' ...' if len(extremes) > 12 else ''}")
    if unadjusted:
        shown = ", ".join(f"{symbol} {date} ({ratio:g} for 1)" for symbol, date, ratio in unadjusted[:12])
        warnings.append(f"{len(unadjusted)} split events the prices look unadjusted for: {shown}{' ...' if len(unadjusted) > 12 else ''}")
    if off_grid:
        shown = ", ".join(f"{item['symbol']} on {item['sessions']} sessions to {item['to']} (lowest {item['lowest']:.2f})" for item in off_grid[:12])
        warnings.append(f"{len(off_grid)} symbols whose closes are off the cent grid, scaled for an event the split list does not hold: {shown}{' ...' if len(off_grid) > 12 else ''}")

    stats = {
        "symbols": len(symbols),
        "sessions": int(panel.dates.size),
        "bars": rows,
        "first": str(panel.dates[0]),
        "last": str(last),
        "fullHistory": int(sum(1 for bars in panel.bars if len(bars) and bars.dates[0] <= panel.dates[0])),
        "symbolsWithGaps": len(gap_shares),
        "inconsistentBars": inconsistent,
        "extremeMoves": len(extremes),
        "splitEvents": split_events,
        "symbolsWithSplits": split_symbols,
        "unadjustedSplits": len(unadjusted),
        "offGridSymbols": off_grid,
        "nearDuplicatePairs": sorted("/".join(sorted(pair)) for pair in found),
    }
    return IntegrityReport(problems, warnings, stats)
