import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _apply_defaults():
    # tarbot_bot profile: loose entry + strict exit
    os.environ.setdefault("BOT_MODEL_ACTIVE", "wick_liquidity_exit_v2")
    os.environ.setdefault("MODEL_MIN_MARKET_FIT", "0.55")
    os.environ.setdefault("MANDATORY_WICK_ENTRY", "1")
    os.environ.setdefault("MANDATORY_WICK_RATIO", "1.1")


def main():
    _apply_defaults()
    from workspace.scripts.core.trade_bot import run_bot_loop
    run_bot_loop()


if __name__ == "__main__":
    main()
