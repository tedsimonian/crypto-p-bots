#!/usr/bin/env python3
"""Generate comparison charts between paper and live trading databases.

Usage:
    uv run python scripts/compare_paper_vs_live.py

Output:
    charts/paper_vs_live_comparison.png
"""

import sqlite3
import os
import sys
from pathlib import Path
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import matplotlib.patches as mpatches

# ── Paths ──────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
PAPER_DB = ROOT / "trade_logs" / "trades_paper.db"
LIVE_DB = ROOT / "trade_logs" / "trades_live.db"
HIST_PAPER_DB = ROOT / "trade_logs" / "historical" / "trades_paper.db"
OUT_DIR = ROOT / "charts"

# ── Colours ────────────────────────────────────────────────────────────
C_PAPER = "#6366f1"     # indigo
C_LIVE = "#f59e0b"      # amber
C_HIST = "#94a3b8"      # slate (historical)
C_WIN = "#22c55e"       # green
C_LOSS = "#ef4444"      # red
C_FLAT = "#94a3b8"      # grey
C_BG = "#0f172a"        # dark navy
C_CARD = "#1e293b"      # slate-800
C_TEXT = "#e2e8f0"       # slate-200
C_GRID = "#334155"       # slate-700


def load_trades(db_path: str) -> list[dict]:
    """Load all trades from a database."""
    if not os.path.exists(db_path):
        return []
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM btc5min_trades ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def load_markets(db_path: str) -> list[dict]:
    """Load market-level data."""
    if not os.path.exists(db_path):
        return []
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM btc5min_markets WHERE trades_count > 0 ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def sells(trades: list[dict]) -> list[dict]:
    return [t for t in trades if t["action"] == "SELL"]


def buys(trades: list[dict]) -> list[dict]:
    return [t for t in trades if t["action"] == "BUY"]


def apply_dark_theme(fig, axes):
    """Apply dark theme to all axes."""
    fig.patch.set_facecolor(C_BG)
    if not isinstance(axes, (list, tuple)):
        axes = axes.flat if hasattr(axes, "flat") else [axes]
    for ax in axes:
        ax.set_facecolor(C_CARD)
        ax.tick_params(colors=C_TEXT, which="both")
        ax.xaxis.label.set_color(C_TEXT)
        ax.yaxis.label.set_color(C_TEXT)
        ax.title.set_color(C_TEXT)
        for spine in ax.spines.values():
            spine.set_color(C_GRID)
        ax.grid(True, color=C_GRID, alpha=0.3, linewidth=0.5)


def plot_win_rate_comparison(ax, paper_sells, live_sells, hist_sells):
    """Bar chart comparing win rates."""
    datasets = []
    labels = []

    if hist_sells:
        wins = sum(1 for s in hist_sells if (s["pnl"] or 0) > 0)
        datasets.append(wins / len(hist_sells) * 100)
        labels.append(f"Hist Paper\n(n={len(hist_sells)})")

    if paper_sells:
        wins = sum(1 for s in paper_sells if (s["pnl"] or 0) > 0)
        datasets.append(wins / len(paper_sells) * 100)
        labels.append(f"Paper\n(n={len(paper_sells)})")

    if live_sells:
        wins = sum(1 for s in live_sells if (s["pnl"] or 0) > 0)
        datasets.append(wins / len(live_sells) * 100)
        labels.append(f"Live\n(n={len(live_sells)})")

    colors = [C_HIST, C_PAPER, C_LIVE][: len(datasets)]
    bars = ax.bar(labels, datasets, color=colors, edgecolor="white", linewidth=0.5, width=0.6)
    for bar, val in zip(bars, datasets):
        ax.text(
            bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
            f"{val:.1f}%", ha="center", va="bottom", color=C_TEXT,
            fontsize=12, fontweight="bold",
        )
    ax.set_ylabel("Win Rate (%)")
    ax.set_title("Win Rate Comparison", fontweight="bold", fontsize=14)
    ax.set_ylim(0, max(datasets) * 1.3 if datasets else 50)


def plot_avg_pnl(ax, paper_sells, live_sells, hist_sells):
    """Grouped bar chart: avg win vs avg loss."""
    groups = []
    group_labels = []

    for label, data, color in [
        ("Hist Paper", hist_sells, C_HIST),
        ("Paper", paper_sells, C_PAPER),
        ("Live", live_sells, C_LIVE),
    ]:
        if not data:
            continue
        wins = [s["pnl"] for s in data if (s["pnl"] or 0) > 0]
        losses = [s["pnl"] for s in data if (s["pnl"] or 0) < 0]
        avg_w = sum(wins) / len(wins) if wins else 0
        avg_l = sum(losses) / len(losses) if losses else 0
        groups.append((label, avg_w, avg_l, color))
        group_labels.append(label)

    if not groups:
        return

    x = range(len(groups))
    width = 0.35
    for i, (label, avg_w, avg_l, color) in enumerate(groups):
        ax.bar(i - width / 2, avg_w, width, color=C_WIN, edgecolor="white",
               linewidth=0.5, alpha=0.85)
        ax.bar(i + width / 2, avg_l, width, color=C_LOSS, edgecolor="white",
               linewidth=0.5, alpha=0.85)
        ax.text(i - width / 2, avg_w + 0.2, f"${avg_w:.2f}", ha="center",
                color=C_TEXT, fontsize=9)
        ax.text(i + width / 2, avg_l - 0.5, f"${avg_l:.2f}", ha="center",
                color=C_TEXT, fontsize=9)

    ax.set_xticks(list(x))
    ax.set_xticklabels(group_labels)
    ax.axhline(y=0, color=C_TEXT, linewidth=0.5, alpha=0.5)
    ax.set_ylabel("Avg PnL ($)")
    ax.set_title("Avg Win vs Avg Loss", fontweight="bold", fontsize=14)
    ax.legend(
        handles=[
            mpatches.Patch(color=C_WIN, label="Avg Win"),
            mpatches.Patch(color=C_LOSS, label="Avg Loss"),
        ],
        loc="upper right", facecolor=C_CARD, edgecolor=C_GRID,
        labelcolor=C_TEXT, fontsize=9,
    )


def plot_exit_reason_breakdown(ax, paper_sells, live_sells):
    """Side-by-side horizontal bar chart of exit reasons."""
    reasons_order = [
        "take_profit", "market_resolution", "stop_loss",
        "hold_exit", "trailing_stop", "exit_window",
    ]
    reason_labels = {
        "take_profit": "Take Profit",
        "market_resolution": "Mkt Resolution",
        "stop_loss": "Stop Loss",
        "hold_exit": "Hold Exit",
        "trailing_stop": "Trailing Stop",
        "exit_window": "Exit Window",
    }

    def count_reasons(data):
        counts = {}
        for s in data:
            r = s.get("exit_reason") or "unknown"
            counts[r] = counts.get(r, 0) + 1
        return counts

    paper_counts = count_reasons(paper_sells) if paper_sells else {}
    live_counts = count_reasons(live_sells) if live_sells else {}

    # Only show reasons that appear in at least one dataset
    all_reasons = [r for r in reasons_order if r in paper_counts or r in live_counts]
    if not all_reasons:
        return

    y = range(len(all_reasons))
    height = 0.35

    p_total = len(paper_sells) if paper_sells else 1
    l_total = len(live_sells) if live_sells else 1

    paper_pcts = [paper_counts.get(r, 0) / p_total * 100 for r in all_reasons]
    live_pcts = [live_counts.get(r, 0) / l_total * 100 for r in all_reasons]

    ax.barh([i + height / 2 for i in y], paper_pcts, height, color=C_PAPER,
            edgecolor="white", linewidth=0.5, label="Paper", alpha=0.85)
    ax.barh([i - height / 2 for i in y], live_pcts, height, color=C_LIVE,
            edgecolor="white", linewidth=0.5, label="Live", alpha=0.85)

    ax.set_yticks(list(y))
    ax.set_yticklabels([reason_labels.get(r, r) for r in all_reasons])
    ax.set_xlabel("% of Exits")
    ax.set_title("Exit Reason Distribution", fontweight="bold", fontsize=14)
    ax.legend(facecolor=C_CARD, edgecolor=C_GRID, labelcolor=C_TEXT, fontsize=9)
    ax.invert_yaxis()


def plot_entry_price_distribution(ax, paper_buys, live_buys):
    """Histogram of entry prices."""
    if paper_buys:
        prices = [b["price"] for b in paper_buys if b["price"] and b["price"] > 0]
        if prices:
            ax.hist(prices, bins=20, alpha=0.7, color=C_PAPER, edgecolor="white",
                    linewidth=0.5, label=f"Paper (n={len(prices)})", density=True)
    if live_buys:
        prices = [b["price"] for b in live_buys if b["price"] and b["price"] > 0]
        if prices:
            ax.hist(prices, bins=15, alpha=0.7, color=C_LIVE, edgecolor="white",
                    linewidth=0.5, label=f"Live (n={len(prices)})", density=True)

    ax.set_xlabel("Entry Price")
    ax.set_ylabel("Density")
    ax.set_title("Entry Price Distribution", fontweight="bold", fontsize=14)
    ax.legend(facecolor=C_CARD, edgecolor=C_GRID, labelcolor=C_TEXT, fontsize=9)
    ax.set_xlim(0, 0.6)


def plot_cumulative_pnl(ax, paper_sells, live_sells):
    """Line chart of cumulative PnL over trades."""
    for label, data, color in [
        ("Paper", paper_sells, C_PAPER),
        ("Live", live_sells, C_LIVE),
    ]:
        if not data:
            continue
        cum_pnl = []
        running = 0.0
        for s in data:
            running += s["pnl"] or 0
            cum_pnl.append(running)
        ax.plot(range(1, len(cum_pnl) + 1), cum_pnl, color=color,
                linewidth=2, label=f"{label} (n={len(data)})", alpha=0.9)
        # Final value annotation
        ax.annotate(
            f"${running:+.2f}", xy=(len(cum_pnl), running),
            color=color, fontsize=10, fontweight="bold",
            xytext=(5, 0), textcoords="offset points",
        )

    ax.axhline(y=0, color=C_TEXT, linewidth=0.5, alpha=0.5, linestyle="--")
    ax.set_xlabel("Trade #")
    ax.set_ylabel("Cumulative PnL ($)")
    ax.set_title("Cumulative PnL Over Time", fontweight="bold", fontsize=14)
    ax.legend(facecolor=C_CARD, edgecolor=C_GRID, labelcolor=C_TEXT, fontsize=9)


def plot_pnl_per_trade(ax, paper_sells, live_sells):
    """Scatter plot of individual trade PnL."""
    for label, data, color, marker in [
        ("Paper", paper_sells, C_PAPER, "o"),
        ("Live", live_sells, C_LIVE, "D"),
    ]:
        if not data:
            continue
        pnls = [s["pnl"] or 0 for s in data]
        colors = [C_WIN if p > 0 else C_LOSS if p < 0 else C_FLAT for p in pnls]
        ax.scatter(
            range(1, len(pnls) + 1), pnls,
            c=colors, marker=marker, s=25, alpha=0.7,
            edgecolors="white", linewidths=0.3,
            label=label,
        )

    ax.axhline(y=0, color=C_TEXT, linewidth=0.5, alpha=0.5, linestyle="--")
    ax.set_xlabel("Trade #")
    ax.set_ylabel("PnL ($)")
    ax.set_title("Individual Trade PnL", fontweight="bold", fontsize=14)
    ax.legend(facecolor=C_CARD, edgecolor=C_GRID, labelcolor=C_TEXT, fontsize=9)


def plot_market_pnl(ax, paper_markets, live_markets):
    """Bar chart of per-market PnL."""
    for label, data, color in [
        ("Paper", paper_markets, C_PAPER),
        ("Live", live_markets, C_LIVE),
    ]:
        if not data:
            continue
        pnls = [m["market_pnl"] or 0 for m in data[-30:]]  # Last 30 markets
        colors = [C_WIN if p > 0 else C_LOSS if p < 0 else C_FLAT for p in pnls]
        ax.bar(
            range(len(pnls)), pnls,
            color=colors, alpha=0.7, edgecolor="white", linewidth=0.3,
            label=f"{label} (last {len(pnls)} mkts)",
        )

    ax.axhline(y=0, color=C_TEXT, linewidth=0.5, alpha=0.5, linestyle="--")
    ax.set_xlabel("Market #")
    ax.set_ylabel("PnL ($)")
    ax.set_title("Per-Market PnL (last 30)", fontweight="bold", fontsize=14)
    ax.legend(facecolor=C_CARD, edgecolor=C_GRID, labelcolor=C_TEXT, fontsize=9)


def plot_summary_table(ax, paper_sells, live_sells, hist_sells):
    """Render a summary stats table."""
    ax.axis("off")

    def stats(data, label):
        if not data:
            return [label, "—", "—", "—", "—", "—"]
        total = len(data)
        wins = sum(1 for s in data if (s["pnl"] or 0) > 0)
        losses = sum(1 for s in data if (s["pnl"] or 0) < 0)
        avg_w = sum(s["pnl"] for s in data if (s["pnl"] or 0) > 0) / wins if wins else 0
        avg_l = sum(s["pnl"] for s in data if (s["pnl"] or 0) < 0) / losses if losses else 0
        total_pnl = sum(s["pnl"] or 0 for s in data)
        return [
            label,
            f"{wins}/{total} ({wins/total*100:.0f}%)",
            f"${avg_w:.2f}",
            f"${avg_l:.2f}",
            f"{abs(avg_w/avg_l):.1f}:1" if avg_l != 0 else "—",
            f"${total_pnl:+.2f}",
        ]

    headers = ["", "Win Rate", "Avg Win", "Avg Loss", "W/L Ratio", "Total PnL"]
    rows = []
    if hist_sells:
        rows.append(stats(hist_sells, "Hist Paper"))
    rows.append(stats(paper_sells, "Paper"))
    rows.append(stats(live_sells, "Live"))

    table = ax.table(
        cellText=rows, colLabels=headers,
        loc="center", cellLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(11)
    table.scale(1, 1.8)

    # Style the table
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor(C_GRID)
        if row == 0:
            cell.set_facecolor(C_PAPER)
            cell.set_text_props(color="white", fontweight="bold")
        else:
            cell.set_facecolor(C_CARD)
            cell.set_text_props(color=C_TEXT)

    ax.set_title(
        "Summary Statistics", fontweight="bold", fontsize=14,
        color=C_TEXT, pad=20,
    )


def main():
    print("Loading databases...")
    paper_trades = load_trades(PAPER_DB)
    live_trades = load_trades(LIVE_DB)
    hist_trades = load_trades(HIST_PAPER_DB)

    paper_markets = load_markets(PAPER_DB)
    live_markets = load_markets(LIVE_DB)

    p_sells = sells(paper_trades)
    l_sells = sells(live_trades)
    h_sells = sells(hist_trades)
    p_buys = buys(paper_trades)
    l_buys = buys(live_trades)

    print(f"  Paper: {len(paper_trades)} trades ({len(p_sells)} sells)")
    print(f"  Live:  {len(live_trades)} trades ({len(l_sells)} sells)")
    print(f"  Hist:  {len(hist_trades)} trades ({len(h_sells)} sells)")

    if not p_sells and not l_sells:
        print("No sell data found in either database. Nothing to chart.")
        sys.exit(1)

    # ── Build the figure ───────────────────────────────────────────────
    fig = plt.figure(figsize=(20, 24))
    fig.suptitle(
        "Paper vs Live Trading Comparison",
        fontsize=22, fontweight="bold", color=C_TEXT, y=0.98,
    )
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    fig.text(
        0.5, 0.96, f"Generated: {timestamp}", ha="center",
        fontsize=10, color=C_GRID,
    )

    gs = fig.add_gridspec(4, 2, hspace=0.35, wspace=0.3,
                          left=0.07, right=0.95, top=0.94, bottom=0.03)

    # Row 1: Summary table + Win rate
    ax_table = fig.add_subplot(gs[0, 0])
    ax_wr = fig.add_subplot(gs[0, 1])

    # Row 2: Avg PnL + Exit reasons
    ax_pnl = fig.add_subplot(gs[1, 0])
    ax_exit = fig.add_subplot(gs[1, 1])

    # Row 3: Entry prices + Cumulative PnL
    ax_entry = fig.add_subplot(gs[2, 0])
    ax_cum = fig.add_subplot(gs[2, 1])

    # Row 4: Individual trade PnL + Market PnL
    ax_scatter = fig.add_subplot(gs[3, 0])
    ax_market = fig.add_subplot(gs[3, 1])

    all_axes = [ax_table, ax_wr, ax_pnl, ax_exit,
                ax_entry, ax_cum, ax_scatter, ax_market]
    apply_dark_theme(fig, all_axes)

    print("Generating charts...")
    plot_summary_table(ax_table, p_sells, l_sells, h_sells)
    plot_win_rate_comparison(ax_wr, p_sells, l_sells, h_sells)
    plot_avg_pnl(ax_pnl, p_sells, l_sells, h_sells)
    plot_exit_reason_breakdown(ax_exit, p_sells, l_sells)
    plot_entry_price_distribution(ax_entry, p_buys, l_buys)
    plot_cumulative_pnl(ax_cum, p_sells, l_sells)
    plot_pnl_per_trade(ax_scatter, p_sells, l_sells)
    plot_market_pnl(ax_market, paper_markets, live_markets)

    # ── Save ───────────────────────────────────────────────────────────
    OUT_DIR.mkdir(exist_ok=True)
    out_path = OUT_DIR / "paper_vs_live_comparison.png"
    fig.savefig(out_path, dpi=150, facecolor=C_BG)
    plt.close(fig)
    print(f"\nSaved: {out_path}")
    print(f"  Size: {out_path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
