#!/bin/zsh
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
FILES=$($PY -c "import json;print(' '.join(json.load(open('data/tradingview/strategy_scripts.json'))))")
$PY tools/pine_runner/run_chunked.py 2016-01-01 2025-01-01 data/tradingview/signals_oos 243_Confluence_TA_System_PRO_Strategy_PF_WR_.pine 230_Confluence_TA_System_Strategy.pine
$PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals ${=FILES}
echo STRAT-RERUN-DONE
