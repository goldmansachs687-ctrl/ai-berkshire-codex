import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts/investment_agent_prices.py'


class PriceCaptureContract(unittest.TestCase):
    def test_cli_rejects_ambiguous_capture_structure_before_calling_engine(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            file = root / 'candles.json'
            output = root / 'output'
            command = [sys.executable, '-B', str(SCRIPT), '--investment-agent', str(root / 'unused-engine'),
                       '--candles', str(file), '--ticker', 'AAPL.US', '--benchmark', 'SPY.US',
                       '--market-close', '2026-11-17T16:00:00-05:00', '--retrieved-at', '2026-11-18T08:00:00+08:00',
                       '--out', str(output)]
            fields = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
            candle = ['2026-11-17T16:00:00-05:00', '10', '12', '9', '11', '100']
            requests = [dict(symbol=symbol, forward_adjust=True, period='day', trade_sessions='intraday')
                        for symbol in ('AAPL.US', 'SPY.US')]
            for name, columns, row, expected in (
                ('duplicate', fields + ['close'], candle + ['11'], 'unique column names'),
                ('short', fields, candle[:-1], 'row does not match'),
                ('long', fields, candle + ['11'], 'row does not match'),
            ):
                with self.subTest(name=name):
                    capture = dict(provider='Longbridge', method='candlesticks', columns=columns,
                                   requests=requests, bars={'AAPL.US': [row], 'SPY.US': [candle]})
                    file.write_text(json.dumps(capture), encoding='utf-8')
                    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(expected, result.stderr)
                    self.assertFalse(output.exists())
