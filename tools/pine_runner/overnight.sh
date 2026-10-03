#!/bin/zsh
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
$PY tools/pine_runner/run_chunked.py 2016-01-01 2025-01-01 data/tradingview/signals_oos 243_Confluence_TA_System_PRO_Strategy_PF_WR_.pine 230_Confluence_TA_System_Strategy.pine 162_Elite_Confluence_Trader.pine 228_Confluence_TA_System_Indicator.pine
$PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals
echo OVERNIGHT-DONE
# second pass: scripts that errored before the compatibility rewrites
for f in $(.venv/bin/python -c "import json;print(' '.join(json.load(open('data/tradingview/error_rerun_list.json'))))"); do rm -f "data/tradingview/signals/${f%.pine}.json"; rm -rf "data/tradingview/signals/_chunks/${f%.pine}"; done
$PY tools/pine_runner/run_chunked.py 2025-01-01 2026-09-25 data/tradingview/signals $(.venv/bin/python -c "import json;print(' '.join(json.load(open('data/tradingview/error_rerun_list.json'))))")
echo ERRPASS-DONE
