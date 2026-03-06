#!/usr/bin/env python3
"""Analyze whether the paper trading rejection model accurately represents
live FOK order failures.

Reads from:
  - trade_logs/trades_paper.db  (order_events table + trades)
  - trade_logs/trades_live.db   (order_events table + trades)

Produces:
  - charts/order_failure_analysis.png  (6-panel comparison chart)
  - Console summary of rejection rates and gaps

Run:
    uv run python scripts/analyze_order_failures.py
"""

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np


ROOT = Path(__file__).resolve().parent.parent
PAPER_DB = ROOT / "trade_logs" / "trades_paper.db"
LIVE_DB = ROOT / "trade_logs" / "trades_live.db"
CHART_DIR = ROOT / "charts"
CHART_DIR.mkdir(exist_ok=True)


# ── Paper model constants (must match paper.py) ──────────────────────
PAPER_REJECTION_RATE = 0.075  # 7.5%
PAPER_SLIPPAGE_MIN = 0.005    # 0.5%
PAPER_SLIPPAGE_MAX = 0.020    # 2.0%
PAPER_LATENCY_TICKS = (1, 4)  # 1-4 tick delay


def _connect(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.exists():
        return None
    return sqlite3.connect(str(db_path))


def _has_table(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def _fetch_order_events(conn: sqlite3.Connection) -> list[dict]:
    """Fetch all order events if the table exists."""
    if not _has_table(conn, "btc5min_order_events"):
        return []
    rows = conn.execute(
        "SELECT timestamp, action, direction, price, amount, status, error_msg, phase "
        "FROM btc5min_order_events ORDER BY id"
    ).fetchall()
    return [
        {
            "timestamp": r[0], "action": r[1], "direction": r[2],
            "price": r[3], "amount": r[4], "status": r[5],
            "error_msg": r[6], "phase": r[7],
        }
        for r in rows
    ]


def _fetch_trades(conn: sqlite3.Connection) -> list[dict]:
    """Fetch all trades."""
    rows = conn.execute(
        "SELECT timestamp, action, direction, price, cost, exit_reason, entry_price "
        "FROM btc5min_trades ORDER BY id"
    ).fetchall()
    return [
        {
            "timestamp": r[0], "action": r[1], "direction": r[2],
            "price": r[3], "cost": r[4], "exit_reason": r[5],
            "entry_price": r[6],
        }
        for r in rows
    ]


def _fetch_session_rejection_stats(conn: sqlite3.Connection) -> list[dict]:
    """Fetch session-level rejection stats if columns exist."""
    try:
        rows = conn.execute(
            "SELECT id, started_at, total_attempts, total_rejections "
            "FROM btc5min_sessions WHERE total_attempts > 0 ORDER BY id"
        ).fetchall()
        return [
            {"session_id": r[0], "started_at": r[1],
             "attempts": r[2], "rejections": r[3]}
            for r in rows
        ]
    except sqlite3.OperationalError:
        return []


def _compute_stats(events: list[dict]) -> dict:
    """Compute rejection rate stats from order events."""
    if not events:
        return {"total": 0, "fills": 0, "rejections": 0, "rate": 0.0,
                "buy_total": 0, "buy_rejections": 0, "buy_rate": 0.0,
                "sell_total": 0, "sell_rejections": 0, "sell_rate": 0.0}

    total = len(events)
    rejected = [e for e in events if e["status"] in ("REJECTED", "FAILED", "CANCELED")]
    fills = total - len(rejected)
    rate = len(rejected) / total * 100 if total > 0 else 0.0

    buy_events = [e for e in events if e["action"] == "BUY"]
    buy_rejected = [e for e in buy_events if e["status"] in ("REJECTED", "FAILED", "CANCELED")]
    buy_rate = len(buy_rejected) / len(buy_events) * 100 if buy_events else 0.0

    sell_events = [e for e in events if e["action"] == "SELL"]
    sell_rejected = [e for e in sell_events if e["status"] in ("REJECTED", "FAILED", "CANCELED")]
    sell_rate = len(sell_rejected) / len(sell_events) * 100 if sell_events else 0.0

    return {
        "total": total, "fills": fills, "rejections": len(rejected), "rate": rate,
        "buy_total": len(buy_events), "buy_rejections": len(buy_rejected), "buy_rate": buy_rate,
        "sell_total": len(sell_events), "sell_rejections": len(sell_rejected), "sell_rate": sell_rate,
    }


def _estimate_paper_rejections(trades: list[dict]) -> dict:
    """When no order_events exist, estimate paper rejections from trade count and known rate."""
    buy_fills = len([t for t in trades if t["action"] == "BUY"])
    sell_fills = len([t for t in trades if t["action"] == "SELL"])
    total_fills = buy_fills + sell_fills

    # Reverse-engineer: fills = attempts * (1 - rate)
    est_attempts = total_fills / (1 - PAPER_REJECTION_RATE) if PAPER_REJECTION_RATE < 1 else total_fills
    est_rejections = est_attempts - total_fills

    return {
        "total": int(round(est_attempts)),
        "fills": total_fills,
        "rejections": int(round(est_rejections)),
        "rate": PAPER_REJECTION_RATE * 100,
        "buy_total": int(round(buy_fills / (1 - PAPER_REJECTION_RATE))),
        "buy_rejections": int(round(buy_fills / (1 - PAPER_REJECTION_RATE) - buy_fills)),
        "buy_rate": PAPER_REJECTION_RATE * 100,
        "sell_total": int(round(sell_fills / (1 - PAPER_REJECTION_RATE))),
        "sell_rejections": int(round(sell_fills / (1 - PAPER_REJECTION_RATE) - sell_fills)),
        "sell_rate": PAPER_REJECTION_RATE * 100,
        "estimated": True,
    }


def _build_charts(
    paper_stats: dict,
    live_stats: dict,
    paper_events: list[dict],
    live_events: list[dict],
    paper_trades: list[dict],
    live_trades: list[dict],
) -> str:
    """Build the 6-panel comparison chart."""
    plt.style.use("dark_background")
    fig, axes = plt.subplots(2, 3, figsize=(20, 12))
    fig.suptitle(
        "Order Failure Analysis — Paper Model vs Live FOK",
        fontsize=18, fontweight="bold", color="white", y=0.98,
    )

    colors = {
        "paper": "#4dabf7",     # blue
        "live": "#ffa726",      # orange
        "reject": "#ef5350",    # red
        "fill": "#66bb6a",      # green
        "target": "#ab47bc",    # purple
    }

    # ── Panel 1: Summary Table ──────────────────────────────────────
    ax = axes[0, 0]
    ax.axis("off")
    ax.set_title("Rejection Rate Summary", fontsize=13, fontweight="bold", pad=15)

    paper_est = paper_stats.get("estimated", False)
    table_data = [
        ["Metric", "Paper" + (" (est.)" if paper_est else ""), "Live", "Gap"],
        [
            "Total Attempts",
            str(paper_stats["total"]),
            str(live_stats["total"]) if live_stats["total"] > 0 else "—",
            "",
        ],
        [
            "Fills",
            str(paper_stats["fills"]),
            str(live_stats["fills"]) if live_stats["total"] > 0 else "—",
            "",
        ],
        [
            "Rejections",
            str(paper_stats["rejections"]),
            str(live_stats["rejections"]) if live_stats["total"] > 0 else "—",
            "",
        ],
        [
            "Rejection Rate",
            f'{paper_stats["rate"]:.1f}%',
            f'{live_stats["rate"]:.1f}%' if live_stats["total"] > 0 else "—",
            f'{paper_stats["rate"] - live_stats["rate"]:+.1f}pp' if live_stats["total"] > 0 else "—",
        ],
        [
            "BUY Rejection",
            f'{paper_stats["buy_rate"]:.1f}%',
            f'{live_stats["buy_rate"]:.1f}%' if live_stats["buy_total"] > 0 else "—",
            f'{paper_stats["buy_rate"] - live_stats["buy_rate"]:+.1f}pp' if live_stats["buy_total"] > 0 else "—",
        ],
        [
            "SELL Rejection",
            f'{paper_stats["sell_rate"]:.1f}%',
            f'{live_stats["sell_rate"]:.1f}%' if live_stats["sell_total"] > 0 else "—",
            f'{paper_stats["sell_rate"] - live_stats["sell_rate"]:+.1f}pp' if live_stats["sell_total"] > 0 else "—",
        ],
    ]
    table = ax.table(
        cellText=table_data, loc="center", cellLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    table.scale(1, 1.5)
    for i in range(len(table_data)):
        for j in range(len(table_data[i])):
            cell = table[i, j]
            cell.set_edgecolor("#555")
            if i == 0:
                cell.set_facecolor("#2a2a2a")
                cell.set_text_props(fontweight="bold", color="white")
            else:
                cell.set_facecolor("#1a1a1a")
                cell.set_text_props(color="#ddd")

    # ── Panel 2: Rejection Rate Comparison Bar ──────────────────────
    ax = axes[0, 1]
    ax.set_title("Overall Rejection Rate", fontsize=13, fontweight="bold")
    labels = ["Paper\n(Configured)", "Live\n(Observed)"]
    values = [paper_stats["rate"], live_stats["rate"]]
    bar_colors = [colors["paper"], colors["live"]]
    bars = ax.bar(labels, values, color=bar_colors, width=0.5, edgecolor="white", linewidth=0.5)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
                f'{val:.1f}%', ha='center', fontsize=14, fontweight='bold', color='white')
    # Target line at 7.5%
    ax.axhline(y=PAPER_REJECTION_RATE * 100, color=colors["target"], linestyle="--",
               linewidth=1.5, alpha=0.8, label=f"Paper model: {PAPER_REJECTION_RATE*100}%")
    ax.set_ylabel("Rejection Rate (%)")
    ax.set_ylim(0, max(values + [PAPER_REJECTION_RATE * 100]) * 1.5 + 1)
    ax.legend(fontsize=9)

    # ── Panel 3: BUY vs SELL Rejection Breakdown ────────────────────
    ax = axes[0, 2]
    ax.set_title("BUY vs SELL Rejection Rates", fontsize=13, fontweight="bold")
    x = np.arange(2)
    width = 0.30
    buy_vals = [paper_stats["buy_rate"], live_stats["buy_rate"]]
    sell_vals = [paper_stats["sell_rate"], live_stats["sell_rate"]]

    ax.bar(x - width/2, buy_vals, width, label="BUY", color=colors["paper"], edgecolor="white", linewidth=0.5)
    ax.bar(x + width/2, sell_vals, width, label="SELL", color=colors["reject"], edgecolor="white", linewidth=0.5)
    ax.set_xticks(x)
    ax.set_xticklabels(["Paper", "Live"])
    ax.set_ylabel("Rejection Rate (%)")
    ax.legend()

    for i, (bv, sv) in enumerate(zip(buy_vals, sell_vals)):
        ax.text(i - width/2, bv + 0.2, f'{bv:.1f}%', ha='center', fontsize=9, color='white')
        ax.text(i + width/2, sv + 0.2, f'{sv:.1f}%', ha='center', fontsize=9, color='white')

    # ── Panel 4: Rejection Timeline (if event data available) ───────
    ax = axes[1, 0]
    ax.set_title("Rejection Events Over Time", fontsize=13, fontweight="bold")

    has_timeline = False
    for label, events, color in [
        ("Paper", paper_events, colors["paper"]),
        ("Live", live_events, colors["live"]),
    ]:
        rejected = [e for e in events if e["status"] in ("REJECTED", "FAILED", "CANCELED")]
        if rejected:
            has_timeline = True
            try:
                times = [datetime.fromisoformat(e["timestamp"]) for e in rejected]
                ax.scatter(times, [label] * len(times), color=color, s=30, alpha=0.7, label=f"{label} ({len(rejected)})")
            except (ValueError, TypeError):
                pass

    if not has_timeline:
        ax.text(0.5, 0.5,
                "No order_events data yet.\n\n"
                "Events will appear after the bot runs\n"
                "with the new logging.\n\n"
                "Currently both paper and live rejections\n"
                "are only tracked in-memory.",
                ha="center", va="center", fontsize=11, color="#999",
                transform=ax.transAxes)
    else:
        ax.legend()
    ax.set_xlabel("Time")

    # ── Panel 5: Paper Model Accuracy Assessment ────────────────────
    ax = axes[1, 1]
    ax.set_title("Paper Model Accuracy", fontsize=13, fontweight="bold")
    ax.axis("off")

    if live_stats["total"] > 0:
        gap = abs(paper_stats["rate"] - live_stats["rate"])
        if gap < 2.0:
            accuracy = "✅ GOOD"
            acc_color = colors["fill"]
            detail = f"Paper {paper_stats['rate']:.1f}% vs Live {live_stats['rate']:.1f}% — within 2pp"
        elif gap < 5.0:
            accuracy = "⚠️ MODERATE"
            acc_color = "#ffd54f"
            detail = f"Paper {paper_stats['rate']:.1f}% vs Live {live_stats['rate']:.1f}% — {gap:.1f}pp gap"
        else:
            accuracy = "❌ NEEDS CALIBRATION"
            acc_color = colors["reject"]
            detail = f"Paper {paper_stats['rate']:.1f}% vs Live {live_stats['rate']:.1f}% — {gap:.1f}pp gap!"

        ax.text(0.5, 0.65, accuracy, ha="center", va="center",
                fontsize=22, fontweight="bold", color=acc_color, transform=ax.transAxes)
        ax.text(0.5, 0.45, detail, ha="center", va="center",
                fontsize=11, color="#ccc", transform=ax.transAxes)

        if live_stats["total"] < 50:
            ax.text(0.5, 0.25,
                    f"⚠ Low sample: only {live_stats['total']} live attempts.\n"
                    "Need 50+ for reliable comparison.",
                    ha="center", va="center", fontsize=10, color="#ff9800",
                    transform=ax.transAxes)
        else:
            recommendation = ""
            if paper_stats["rate"] > live_stats["rate"] + 2:
                recommendation = (
                    f"📉 Paper over-rejects. Consider lowering\n"
                    f"_REJECTION_RATE from {PAPER_REJECTION_RATE*100:.1f}% "
                    f"to ~{live_stats['rate']:.1f}%"
                )
            elif paper_stats["rate"] < live_stats["rate"] - 2:
                recommendation = (
                    f"📈 Paper under-rejects. Consider raising\n"
                    f"_REJECTION_RATE from {PAPER_REJECTION_RATE*100:.1f}% "
                    f"to ~{live_stats['rate']:.1f}%"
                )
            else:
                recommendation = "✅ Paper model matches live data well."

            ax.text(0.5, 0.20, recommendation, ha="center", va="center",
                    fontsize=10, color="#ccc", transform=ax.transAxes)
    else:
        ax.text(0.5, 0.5,
                "Insufficient live data.\n\n"
                "Run the bot in live mode to collect\n"
                "FOK rejection data for calibration.",
                ha="center", va="center", fontsize=11, color="#999",
                transform=ax.transAxes)

    # ── Panel 6: Simulation Parameters ──────────────────────────────
    ax = axes[1, 2]
    ax.set_title("Paper Realism Parameters", fontsize=13, fontweight="bold")
    ax.axis("off")

    params = [
        ("Rejection Rate", f"{PAPER_REJECTION_RATE*100:.1f}%", "Flat random per order"),
        ("Slippage Range", f"{PAPER_SLIPPAGE_MIN*100:.1f}% – {PAPER_SLIPPAGE_MAX*100:.1f}%", "Variable per trade"),
        ("Latency Buffer", f"{PAPER_LATENCY_TICKS[0]}–{PAPER_LATENCY_TICKS[1]} ticks", "Stale price execution"),
        ("Rejection Scope", "BUY + SELL", "Both order types"),
        ("Rejection Status", "REJECTED", "FOK response code"),
    ]

    y_start = 0.85
    for i, (param, value, note) in enumerate(params):
        y = y_start - i * 0.15
        ax.text(0.05, y, param, fontsize=11, fontweight="bold", color="white",
                transform=ax.transAxes)
        ax.text(0.45, y, value, fontsize=11, color=colors["paper"],
                transform=ax.transAxes)
        ax.text(0.45, y - 0.05, note, fontsize=8, color="#888",
                transform=ax.transAxes)

    # ── Data source note ────────────────────────────────────────────
    data_note = (
        f"Paper: {paper_stats['fills']} fills"
        f" / {paper_stats['rejections']} rejections"
        f" {'(estimated)' if paper_est else '(observed)'}"
        f"  |  Live: {live_stats['fills']} fills"
        f" / {live_stats['rejections']} rejections"
    )
    fig.text(0.5, 0.01, data_note, ha="center", fontsize=9, color="#888")

    plt.tight_layout(rect=[0, 0.03, 1, 0.95])
    out_path = CHART_DIR / "order_failure_analysis.png"
    fig.savefig(str(out_path), dpi=150, facecolor="black", bbox_inches="tight")
    plt.close(fig)
    return str(out_path)


def main():
    print("=" * 70)
    print("ORDER FAILURE ANALYSIS — Paper Model vs Live FOK")
    print("=" * 70)
    print()

    # ── Load data ───────────────────────────────────────────────────
    paper_conn = _connect(PAPER_DB)
    live_conn = _connect(LIVE_DB)

    if not paper_conn and not live_conn:
        print("ERROR: No database files found. Run the bot first.")
        sys.exit(1)

    paper_events = _fetch_order_events(paper_conn) if paper_conn else []
    live_events = _fetch_order_events(live_conn) if live_conn else []
    paper_trades = _fetch_trades(paper_conn) if paper_conn else []
    live_trades = _fetch_trades(live_conn) if live_conn else []

    print(f"Paper DB: {len(paper_events)} order events, {len(paper_trades)} trades")
    print(f"Live DB:  {len(live_events)} order events, {len(live_trades)} trades")
    print()

    # ── Compute stats ───────────────────────────────────────────────
    if paper_events:
        paper_stats = _compute_stats(paper_events)
        print("Paper rejection stats (from order_events):")
    else:
        paper_stats = _estimate_paper_rejections(paper_trades)
        print("Paper rejection stats (ESTIMATED from trade count + 7.5% rate):")
    print(f"  Total attempts:   {paper_stats['total']}")
    print(f"  Fills:            {paper_stats['fills']}")
    print(f"  Rejections:       {paper_stats['rejections']}")
    print(f"  Rejection rate:   {paper_stats['rate']:.1f}%")
    print(f"  BUY rejections:   {paper_stats['buy_rejections']}/{paper_stats['buy_total']} ({paper_stats['buy_rate']:.1f}%)")
    print(f"  SELL rejections:  {paper_stats['sell_rejections']}/{paper_stats['sell_total']} ({paper_stats['sell_rate']:.1f}%)")
    print()

    if live_events:
        live_stats = _compute_stats(live_events)
        print("Live rejection stats (from order_events):")
    else:
        live_stats = _compute_stats([])
        print("Live rejection stats (NO DATA — order_events table empty):")
        print("  ⚠ Run the bot in live mode to start collecting FOK rejection data.")
        print("  The new log_order_event() calls will populate this table.")
    print(f"  Total attempts:   {live_stats['total']}")
    print(f"  Fills:            {live_stats['fills']}")
    print(f"  Rejections:       {live_stats['rejections']}")
    print(f"  Rejection rate:   {live_stats['rate']:.1f}%")
    print()

    # ── Analysis ────────────────────────────────────────────────────
    print("=" * 70)
    print("ANALYSIS")
    print("=" * 70)
    print()

    if live_stats["total"] > 0:
        gap = abs(paper_stats["rate"] - live_stats["rate"])
        if gap < 2.0:
            print("✅ Paper rejection model is well-calibrated!")
            print(f"   Paper: {paper_stats['rate']:.1f}% vs Live: {live_stats['rate']:.1f}% (gap: {gap:.1f}pp)")
        elif gap < 5.0:
            print("⚠ Paper rejection model has moderate deviation.")
            print(f"   Paper: {paper_stats['rate']:.1f}% vs Live: {live_stats['rate']:.1f}% (gap: {gap:.1f}pp)")
            print(f"   Consider adjusting _REJECTION_RATE to {live_stats['rate']:.1f}%")
        else:
            print("❌ Paper rejection model needs recalibration!")
            print(f"   Paper: {paper_stats['rate']:.1f}% vs Live: {live_stats['rate']:.1f}% (gap: {gap:.1f}pp)")
            print(f"   Strongly recommend updating _REJECTION_RATE to ~{live_stats['rate']:.1f}%")

        if live_stats["total"] < 50:
            print()
            print(f"   ⚠ Low sample size: only {live_stats['total']} attempts.")
            print("   Need 50+ attempts for a reliable comparison.")
    else:
        print("📊 Waiting for live data...")
        print()
        print("   The paper model uses a flat 7.5% rejection rate.")
        print("   Once the bot runs in live mode with the new logging,")
        print("   we can compare actual FOK rejection rates and calibrate.")
        print()
        print("   Key questions this analysis will answer:")
        print("   1. Is 7.5% too high or too low?")
        print("   2. Do BUY and SELL rejections differ?")
        print("   3. Does rejection rate vary by market phase?")
        print("   4. Does price level affect rejection probability?")

    print()

    # ── Generate chart ──────────────────────────────────────────────
    out_path = _build_charts(
        paper_stats, live_stats,
        paper_events, live_events,
        paper_trades, live_trades,
    )
    print(f"📈 Chart saved: {out_path}")

    if paper_conn:
        paper_conn.close()
    if live_conn:
        live_conn.close()


if __name__ == "__main__":
    main()
