"""Main execution entry point for the HTF expert environment.

Usage:
    python run.py --server --port 8000
    python run.py --cli --ticker AAPL
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

import uvicorn

# Ensure the project root is importable when run as a script.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from environment import state  # noqa: E402
from environment.environment import Environment  # noqa: E402


async def run_cli_demo(ticker: str) -> None:
    print("=" * 65)
    print(" HTF EXPERT ENVIRONMENT // MULTI-AGENT INFERENCE SYSTEM")
    print("=" * 65)
    env = Environment()

    print(f"\n[1] HARVESTER: Ingesting company intelligence and news pins for {ticker}...")
    await env.harvester.harvest_ticker(ticker)

    print("\n[2] KNOWLEDGEBASE: Querying the Librarian for pinned news & affiliations...")
    company = env.librarian.get_company(ticker) or {}
    pins = env.librarian.get_company_pins(ticker, 10)
    print(f"    -> Company: {company.get('name')} | Sector: {company.get('sector')}")
    print(f"    -> Authenticity Score: {company.get('authenticity_score')}")
    print(f"    -> Pinned News Toasts: {len(pins)}")
    for pin in pins[:2]:
        print(f"       * [{pin['source']}] {pin['title']} (Sent: {pin['sentiment']:.2f}, Auth: {pin['authenticity']:.2f})")

    print("\n[3] BOT HANGAR: Triggering the multi-agent reasoning cycle...")
    cycle = env.hangar.cycle(ticker)
    quant = cycle["quant"]
    hypothesis = cycle.get("hypothesis") or {}
    print(f"    -> QUANT: {quant['stance'].upper()} {quant['positionScore']:.1f} (conf {quant['confidence'] * 100:.0f}%)")
    print(f"    -> TRACKER: Pins={quant['tracker']['facts']['pinCount']} | Sentiment={quant['tracker']['facts']['sentiment']}")
    print(f"    -> HYPOTHESIST: Direction={hypothesis.get('direction', 'n/a')} | Expected Move={hypothesis.get('expectedMovePct', 0)}% | Conf={hypothesis.get('confidence', 0)}")
    if hypothesis.get("rationale"):
        print(f"    -> Reason: {hypothesis['rationale']}")

    banker = state.load().get("banker") or {}
    open_trades = list((banker.get("open") or {}).values())
    if open_trades:
        for trade in open_trades:
            print(f"\n[4] BANKER: Paper {trade['action']} {trade['shares']} sh @ ${trade['entry_price']} (allocated ${trade['allocated_capital']})")
    else:
        print("\n[4] BANKER: No paper position opened (risk & confidence constraints).")

    print("\n[5] SYSTEM STATUS:")
    dashboard = env.dashboard()
    print(f"    -> Plugins: {[p['name'] for p in dashboard['plugins']]}")
    print(f"    -> Paper capital: ${banker.get('capital')}")
    print(f"    -> Toolbox tools: {dashboard['hangar']['toolbox']['tools']}")
    print("\n[OK] Multi-agent cycle completed (paper only; no live execution).")


def main() -> None:
    parser = argparse.ArgumentParser(description="HTF expert environment")
    parser.add_argument("--server", action="store_true", help="Launch the FastAPI server with pluggable UI shells")
    parser.add_argument("--cli", action="store_true", help="Run a one-shot multi-agent CLI cycle")
    parser.add_argument("--ticker", type=str, default="AAPL", help="Ticker for the CLI cycle")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Server host")
    parser.add_argument("--port", type=int, default=int(os.environ.get("HTF_BACKEND_PORT", "8000")), help="Server port")
    parser.add_argument("--reload", action="store_true", help="Reload on code changes (development)")
    args = parser.parse_args()

    if args.cli or not args.server:
        asyncio.run(run_cli_demo(args.ticker))
        if not args.server:
            print("\nTo start the web dashboard with pluggable UI shells, run:")
            print(f"    python run.py --server --port {args.port}")
            return

    print(f"\n[Web] Launching HTF expert environment on http://{args.host}:{args.port}...")
    uvicorn.run("web.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
