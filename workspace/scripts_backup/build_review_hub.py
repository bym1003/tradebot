import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "workspace" / "runs"
REVIEW_DIR = ROOT / "workspace" / "review_hub"


def _load_json(path: Path, default: Any):
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    if not path.exists():
        return rows
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        return rows
    return rows


def find_latest_run() -> Path:
    if not RUNS_DIR.exists():
        raise FileNotFoundError(f"runs dir not found: {RUNS_DIR}")
    runs = [p for p in RUNS_DIR.iterdir() if p.is_dir()]
    if not runs:
        raise FileNotFoundError("no run folder found")
    return max(runs, key=lambda p: p.stat().st_mtime)


def compute_metrics(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = len(history)
    wins = sum(1 for h in history if float(h.get("pnl", 0)) > 0)
    losses = sum(1 for h in history if float(h.get("pnl", 0)) < 0)
    breakevens = sum(1 for h in history if float(h.get("pnl", 0)) == 0)
    total_pnl = sum(float(h.get("pnl", 0)) for h in history)
    denominator = wins + losses
    win_rate = (wins / denominator * 100.0) if denominator else 0.0
    avg_pnl = (total_pnl / closed) if closed else 0.0
    return {
        "closed_trades": closed,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "win_rate_pct": round(win_rate, 2),
        "total_pnl": round(total_pnl, 4),
        "avg_pnl": round(avg_pnl, 4),
    }


def write_trades_csv(path: Path, history: List[Dict[str, Any]]):
    fields = [
        "id",
        "symbol",
        "side",
        "entry_price",
        "close_price",
        "pnl",
        "leverage",
        "open_time",
        "close_time",
        "close_reason",
    ]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for h in history:
            writer.writerow({k: h.get(k, "") for k in fields})


def write_summary_md(path: Path, summary: Dict[str, Any]):
    metrics = summary["metrics"]
    sig = summary.get("last_signal", {})
    logs = sig.get("logs", [])

    lines = [
        "# SMC Strategy Review Summary",
        "",
        f"- Generated At: {summary['generated_at']}",
        f"- Run Folder: {summary['run_dir']}",
        "",
        "## Performance",
        f"- Closed Trades: {metrics['closed_trades']}",
        f"- Wins / Losses: {metrics['wins']} / {metrics['losses']}",
        f"- Win Rate: {metrics['win_rate_pct']}%",
        f"- Total PnL: {metrics['total_pnl']}",
        f"- Avg PnL: {metrics['avg_pnl']}",
        "",
        "## Last Signal",
        f"- Action: {sig.get('action', 'n/a')}",
        f"- Reason: {sig.get('reason', 'n/a')}",
        f"- Bias: {sig.get('bias', 'n/a')}",
        f"- Killzone: {sig.get('killzone', 'n/a')}",
        "",
        "## SMC Pipeline Logs",
    ]
    if logs:
        for step in logs:
            lines.append(
                f"- Step {step.get('step', '?')}: {step.get('name', '')} | passed={step.get('passed', False)} | details={step.get('details', '')}"
            )
    else:
        lines.append("- No pipeline logs found.")

    lines.extend(
        [
            "",
            "## LLM Review Prompt",
            "Please review this folder with focus on SMC validity, risk-control, and parameter drift.",
            "Prioritize: 1) why trades win/lose, 2) which SMC vetoes are ineffective, 3) actionable parameter updates.",
        ]
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    run_dir = find_latest_run()
    logs_dir = run_dir / "logs"
    bot_state = _load_json(logs_dir / "bot_state.json", {})
    broker = _load_json(logs_dir / "virtual_broker.json", {})
    paper_trades = _load_jsonl(logs_dir / "paper_trades.jsonl")

    history = broker.get("history", [])
    open_positions = broker.get("positions", [])
    metrics = compute_metrics(history)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = REVIEW_DIR / ts
    raw_dir = out_dir / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    summary = {
        "generated_at": datetime.now().isoformat(),
        "run_dir": str(run_dir),
        "metrics": metrics,
        "open_positions": open_positions,
        "last_signal": bot_state.get("last_signal", {}),
        "bot_status": bot_state.get("status"),
        "paper_trades_count": len(paper_trades),
    }

    with open(out_dir / "summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    with open(out_dir / "bot_state_snapshot.json", "w", encoding="utf-8") as f:
        json.dump(bot_state, f, indent=2, ensure_ascii=False)

    with open(out_dir / "paper_trades_snapshot.json", "w", encoding="utf-8") as f:
        json.dump(paper_trades, f, indent=2, ensure_ascii=False)

    write_trades_csv(out_dir / "closed_trades.csv", history)
    write_summary_md(out_dir / "summary.md", summary)

    for raw_name in ["bot_state.json", "virtual_broker.json", "paper_trades.jsonl"]:
        src = logs_dir / raw_name
        if src.exists():
            with open(src, "rb") as rf:
                data = rf.read()
            with open(raw_dir / raw_name, "wb") as wf:
                wf.write(data)

    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    with open(REVIEW_DIR / "LATEST.txt", "w", encoding="utf-8") as f:
        f.write(str(out_dir))

    print(f"[review_hub] generated: {out_dir}")


if __name__ == "__main__":
    main()
