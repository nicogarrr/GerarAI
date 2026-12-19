"""Execute the repository's real Yahoo candle adapter without importing the API app.

AST extraction isolates this one adapter from heavyweight optional API dependencies.
The function body is never rewritten. Fake HTTP only supplies the upstream payload.
"""
import ast
import json
import math
from pathlib import Path
import re
import sys
from types import SimpleNamespace
class FakeHTTPError(Exception):
    pass

httpx = SimpleNamespace(Client=object, HTTPError=FakeHTTPError, Timeout=lambda *args, **kwargs: (args, kwargs))

module = ast.parse(Path('data-engine/app/api/routes/market.py').read_text())
functions = [node for node in module.body if isinstance(node, ast.FunctionDef) and node.name in ('_fetch_yahoo_candles', '_yahoo_chart_get')]
functions += [node for node in module.body if isinstance(node, ast.ClassDef) and node.name == '_YahooCandlesUnavailable']
# The production adapter uses this real module constant. Missing globals must
# fail loudly, never be swallowed by a fake HTTPError=Exception.
functions += [node for node in module.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == '_YAHOO_CANDLES_TIMEOUT' for target in node.targets)]
# yahoo_chart_symbol vive en el conector compartido (market.py lo importa con
# alias _yahoo_chart_symbol); se extrae de su modulo real igual que el adapter.
connector = ast.parse(Path('data-engine/app/services/connectors/yahoo.py').read_text())
functions += [node for node in connector.body if isinstance(node, ast.FunctionDef) and node.name == 'yahoo_chart_symbol']
class _FakeStatus:
    def record_reachable(self): pass
    def release_probe(self): pass
class _FakeRegistry:
    def should_use_fallback(self, key): return False, None
    def get_status(self, key): return _FakeStatus()
    def record_success(self, key, elapsed_ms=0.0): pass
    def record_failure(self, key, error): pass
class YahooBusy(RuntimeError):
    pass
namespace = {'math': math, 'httpx': httpx, '_YAHOO_CHART_URL': 'https://query1.finance.yahoo.com/v8/finance/chart', '_YAHOO_CHART_FALLBACK_URL': 'https://query2.finance.yahoo.com/v8/finance/chart', '_SHARE_CLASS_DOTTED': re.compile(r'^([A-Z]{1,5})\.([AB])$'), 'pace_sync': lambda max_wait=1.0: None, 'YahooBusy': YahooBusy, 'blocked_seconds': lambda: 0.0, 'note_rate_limited': lambda value: None, 'get_data_source_registry': lambda: _FakeRegistry()}
exec(compile(ast.Module(body=functions, type_ignores=[]), '<real-market-adapter>', 'exec'), namespace)
namespace['_yahoo_chart_symbol'] = namespace['yahoo_chart_symbol']
class Response:
    status_code = 200
    def json(self):
        return json.loads(sys.stdin.read())
class Client:
    def get(self, *args, **kwargs):
        return Response()
print(json.dumps(namespace['_fetch_yahoo_candles'](Client(), 'HIMS', 0, 2000000000, '1d')))
