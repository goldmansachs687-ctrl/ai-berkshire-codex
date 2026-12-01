"""Fetch US earnings data and freeze current consensus for a research run."""
import argparse
import contextlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import importlib
import importlib.metadata
import io
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from consensus_gap import INPUT_FILE as CONSENSUS_FILE, validate_consensus_gap
from delivery_dependencies import read_file
from market_data import frame_dataset, iso_date, persist, query_worker, runtime_config, runtime_incomplete
from provider_network import dns_failure, dns_incomplete, network_check
from research_run import save, write_lock

US_EXCHANGES = {'NMS', 'NGM', 'NCM', 'NYQ', 'ASE', 'PCX', 'BTS', 'BATS'}
FREEZE = 'freeze-consensus'
FREEZE_PERIODS = ('0q', '+1q', '0y', '+1y')
FREEZE_METRICS = {
    'revenue_estimate': ('营收', 'units', 'Yahoo Finance 營收，財期與口徑待核'),
    'earnings_estimate': ('EPS', 'per share', 'Yahoo Finance EPS，財期與 GAAP/Non-GAAP 待核'),
}
FREEZE_NOTE = '已凍結公告前賣方快照，須核對實際財期與 GAAP/Non-GAAP 口徑後再填入本方模型值'
MODES = {
    'estimates': ('earnings_estimate', 'revenue_estimate', 'eps_trend', 'eps_revisions',
                  'growth_estimates', 'earnings_history'),
    'recap': ('earnings_dates', 'earnings_history', 'quarterly_income_stmt',
              'quarterly_cashflow', 'quarterly_balance_sheet'),
    FREEZE: tuple(FREEZE_METRICS),
}


def local_today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def change(actual, reference):
    """Null and zero references are not zero-percent changes."""
    a, b = number(actual), number(reference)
    if a is None or b is None:
        return {'difference': None, 'percent': None, 'reason': 'MISSING_VALUE'}
    return {'difference': str(a - b), 'percent': str((a - b) / abs(b) * 100) if b else None,
            'reason': None if b else 'ZERO_REFERENCE'}


def estimate_summary(dataset):
    result = []
    if dataset is None:
        return result
    for period, row in zip(dataset.get('row_labels', []), dataset['rows']):
        current = number(row.get('current'))
        revisions = {window: change(current, row.get(window))
                     for window in ('7daysAgo', '30daysAgo', '60daysAgo', '90daysAgo')}
        result.append({'period_label': str(period), 'current': str(current) if current is not None else None,
                       'changes': revisions})
    return result


def earnings_summary(dataset):
    """Compare only the provider's paired values; leave accounting basis unresolved."""
    result = []
    if dataset is None:
        return result
    for period, row in zip(dataset.get('row_labels', []), dataset['rows']):
        actual, estimate = number(row.get('epsActual')), number(row.get('epsEstimate'))
        result.append({'fiscal_period_end': str(period),
                       'actual_eps': str(actual) if actual is not None else None,
                       'estimated_eps': str(estimate) if estimate is not None else None,
                       'comparison': change(actual, estimate),
                       'basis': 'PROVIDER_PAIR_UNVERIFIED; confirm GAAP/adjusted, fiscal period, currency and ADR units'})
    return result


def price_reaction(dataset, pre_session, post_session, today_ny=None):
    """Use two explicitly verified sessions, never infer earnings timing from midnight."""
    if not pre_session or not post_session:
        return {'status': 'NOT_COMPUTED', 'reason': 'VERIFIED_SESSIONS_REQUIRED'}
    today_ny = today_ny or datetime.now(ZoneInfo('America/New_York')).date().isoformat()
    # Conservatively exclude the current NY session (daily bar may still be partial).
    if post_session >= today_ny:
        return {'status': 'PENDING', 'reason': 'POST_SESSION_NOT_CONFIRMED_COMPLETE'}
    if dataset is not None and dataset['status'] == 'ERROR':
        return {'status': 'INCOMPLETE', 'reason': 'PRICE_EXPORT_FAILED'}
    if dataset is None or not dataset['rows'] or 'Close' not in dataset['columns']:
        return {'status': 'PENDING', 'reason': 'MISSING_CLOSES'}
    if dataset['truncated']:
        return {'status': 'INCOMPLETE', 'reason': 'PRICE_EXPORT_TRUNCATED'}
    try:
        times = [datetime.fromisoformat(label) for label in dataset['row_labels']]
    except ValueError:
        return {'status': 'INCOMPLETE', 'reason': 'UNKNOWN_PRICE_TIMEZONE'}
    if any(time.utcoffset() is None for time in times):
        return {'status': 'INCOMPLETE', 'reason': 'UNKNOWN_PRICE_TIMEZONE'}
    rows = [(time.astimezone(ZoneInfo('America/New_York')).date().isoformat(), row)
            for time, row in zip(times, dataset['rows'])]
    pre_rows = [row for day, row in rows if day == pre_session]
    post_rows = [row for day, row in rows if day == post_session]
    if len(pre_rows) != 1 or len(post_rows) != 1:
        return {'status': 'PENDING', 'reason': 'EXACT_SESSION_CLOSE_MISSING'}
    if 'Stock Splits' not in dataset['columns']:
        return {'status': 'INCOMPLETE', 'reason': 'SPLIT_STATUS_UNKNOWN'}
    splits = [number(row.get('Stock Splits')) for day, row in rows if pre_session < day <= post_session]
    if any(x is None or x != 0 for x in splits):
        return {'status': 'INCOMPLETE', 'reason': 'SPLIT_IN_WINDOW_OR_UNKNOWN'}
    pre = number(pre_rows[0].get('Close'))
    post = number(post_rows[0].get('Close'))
    if pre is None or post is None or pre <= 0 or post <= 0:
        return {'status': 'INCOMPLETE', 'reason': 'INVALID_CLOSE'}
    return {'status': 'CALCULATED', 'pre_session': pre_session, 'post_session': post_session,
            'pre_close': str(pre), 'post_close': str(post), 'change_pct': change(post, pre)['percent'],
            'basis': 'unadjusted regular-session close; excludes dividends; not causal attribution'}


def export_frame(name, frame, limit):
    dataset = frame_dataset(name, frame, limit)
    if frame is not None:
        dataset['row_labels'] = [str(x) for x in frame.head(limit).index]
        dataset['index_timezone'] = str(getattr(frame.index, 'tz', None))
    dataset['status'] = ('INCOMPLETE' if dataset['truncated'] else
                         'FETCHED' if dataset['exported_rows'] else 'EMPTY')
    return dataset


def validate(args):
    if args.command == 'doctor':
        return
    if not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}', args.symbol):
        raise ValueError('Use an explicit US ticker, not a local numeric code.')
    if args.as_of != local_today():
        raise ValueError('Yahoo live snapshots cannot satisfy a historical/future as-of query. Use saved bundles.')
    if args.command == FREEZE:
        if Path(args.output).name != CONSENSUS_FILE:
            raise ValueError(f'--output must name {CONSENSUS_FILE} in the research directory.')
        return
    if not 1 <= args.limit <= 2000:
        raise ValueError('limit must be in 1..2000')
    sessions = [args.pre_session, args.post_session, args.timing_source]
    if any(sessions) and not all(sessions):
        raise ValueError('Reaction requires pre-session, post-session and a verified timing-source URL together.')
    if all(sessions):
        if args.command != 'recap' or not args.pre_session < args.post_session <= local_today():
            raise ValueError('Invalid recap session range')
        if not args.timing_source.startswith('https://'):
            raise ValueError('Use the verified issuer/exchange earnings schedule HTTPS URL.')


def failed_dataset(name, exc):
    result = {'name': name, 'status': 'ERROR', 'exported_rows': 0, 'error_type': type(exc).__name__}
    if dns_failure(exc):
        result['error_code'] = 'PROVIDER_DNS_UNAVAILABLE'
    return result


def fetch(args, yf):
    ticker = yf.Ticker(args.symbol)
    info = ticker.get_info()
    security = {key: info.get(key) for key in ('symbol', 'longName', 'exchange', 'fullExchangeName',
                                              'quoteType', 'currency', 'financialCurrency', 'exchangeTimezoneName')}
    if (str(info.get('symbol', '')).upper() != args.symbol or info.get('exchange') not in US_EXCHANGES
            or info.get('quoteType') != 'EQUITY'):
        return {'status': 'INCOMPLETE', 'error_code': 'US_EQUITY_NOT_VERIFIED', 'security': security,
                'datasets': [], 'warnings': ['No implicit conversion of foreign shares or ADRs.']}
    exported, datasets = {}, []
    for name in MODES[args.command]:
        try:
            frame = ticker.get_earnings_dates(limit=12) if name == 'earnings_dates' else getattr(ticker, name)
            dataset = export_frame(name, frame, args.limit)
            dataset['provider_method'] = 'yfinance.Ticker.' + name
            exported[name] = dataset
            datasets.append(dataset)
        except Exception as exc:
            datasets.append(failed_dataset(name, exc))
    summary = {}
    if args.command != 'recap':
        summary['eps_revisions'] = estimate_summary(exported.get('eps_trend'))
    else:
        summary['provider_eps_comparisons'] = earnings_summary(exported.get('earnings_history'))
        prices = None
        if args.pre_session:
            try:
                frame = ticker.history(start=args.pre_session,
                                        end=(date.fromisoformat(args.post_session) + timedelta(days=1)).isoformat(),
                                        auto_adjust=False, actions=True)
                prices = export_frame('reaction_prices', frame, args.limit)
            except Exception as exc:
                prices = failed_dataset('reaction_prices', exc)
            datasets.append(prices)
        summary['price_reaction'] = price_reaction(prices, args.pre_session, args.post_session)
        summary['timing_source'] = args.timing_source
    complete = all(d['status'] == 'FETCHED' for d in datasets)
    if args.command == 'recap' and args.pre_session and summary['price_reaction']['status'] != 'CALCULATED':
        complete = False
    return {'status': 'FETCHED' if complete else 'INCOMPLETE', 'security': security,
            'datasets': datasets, 'summary': summary,
            'sources': [{'source': f'https://finance.yahoo.com/quote/{args.symbol}/{page}/',
                         'locator': ', '.join(MODES[args.command]),
                         'origin_group': f'yahoo-finance:{args.symbol}'}
                        for page in (('analysis',) if args.command != 'recap' else ('analysis', 'financials', 'history'))],
            'warnings': [
                'Retrieved current snapshot, not an evidence PASS or a point-in-time archive.',
                'All Yahoo endpoints share one source family; do not count them as independent sources.',
                'Verify fiscal period, trading/financial currency, adjusted EPS and ADR share basis against issuer/SEC.',
                '0q/+1q/0y/+1y are provider-relative labels; retain actual fiscal period before comparing snapshots.',
                'Consensus estimates are market expectations, not company guidance or the analyst model.',
                'Do not infer revenue surprise without same-period, same-basis pre-release consensus.',
                'Historical statement rows may be restated; current consensus cannot support historical backtests.',
            ]}


def _estimate_rows(result):
    datasets = {item['name']: item for item in result.get('datasets', [])}
    exported = {}
    for name in FREEZE_METRICS:
        dataset = datasets.get(name)
        if not dataset or dataset.get('status') != 'FETCHED' or dataset.get('truncated'):
            raise ValueError(f'{name} is unavailable for a consensus snapshot.')
        rows = dataset.get('rows', [])
        labels = dataset.get('row_labels', [])
        if len(rows) != len(labels) or len(labels) != len(set(labels)):
            raise ValueError(f'{name} has unusable period labels.')
        exported[name] = {label: row for label, row in zip(labels, rows) if label in FREEZE_PERIODS}
    return exported


def _snapshot(args, result):
    security = result.get('security') or {}
    if (security.get('symbol', '').upper() != args.symbol or security.get('exchange') not in US_EXCHANGES
            or security.get('quoteType') != 'EQUITY'):
        raise ValueError('Consensus snapshot requires a verified matching US equity.')
    tables = _estimate_rows(result)
    fetched_at = result['accessed_at']
    source = f'Yahoo Finance · {fetched_at} UTC · https://finance.yahoo.com/quote/{args.symbol}/analysis/'
    currencies = set()
    metrics = []
    for period in FREEZE_PERIODS:
        for table, (metric, unit, basis) in FREEZE_METRICS.items():
            row = tables[table].get(period, {})
            value = number(row.get('avg'))
            coverage = number(row.get('numberOfAnalysts'))
            if coverage is not None and coverage <= 0:
                value = None
            if value is not None:
                currency = row.get('currency') or security.get('financialCurrency')
                if not isinstance(currency, str) or not re.fullmatch(r'[A-Z]{3}', currency):
                    raise ValueError('Estimate currency is unverified.')
                currencies.add(currency)
            metrics.append({
                'period': period, 'metric_name': metric, 'unit': unit, 'basis': basis,
                'consensus': str(value) if value is not None else None,
                'our_base': None, 'implied_by_price': None, 'gap_summary': FREEZE_NOTE,
                'snapshot_as_of': args.as_of, 'consensus_source': source,
            })
    if len(currencies) != 1:
        raise ValueError('Snapshots require usable estimates in a common verified currency.')
    return {
        'symbol': args.symbol, 'as_of_date': args.as_of, 'currency': currencies.pop(),
        'consensus_source': source, 'metrics': metrics,
    }


def _metric_key(row):
    name = row['metric_name'].strip().casefold()
    if name in {'營收', 'revenue'}:
        name = '营收'
    return row['period'].strip(), name, row.get('snapshot_as_of')


def _merge_snapshot(existing, fresh):
    validate_consensus_gap(existing)
    if existing['symbol'].strip().upper() != fresh['symbol'] or existing['currency'] != fresh['currency']:
        raise ValueError('Existing snapshot symbol and currency must match the new data.')
    if existing['as_of_date'] > fresh['as_of_date']:
        raise ValueError('Existing snapshot is dated after the new capture.')

    previous = []
    for row in existing['metrics']:
        old_row = dict(row)
        if row['period'].strip() in FREEZE_PERIODS:
            old_row.setdefault('snapshot_as_of', existing['as_of_date'])
        if row['consensus'] is not None and not old_row.get('consensus_source'):
            old_row['consensus_source'] = existing['consensus_source']
        previous.append(old_row)

    merged = []
    for row in fresh['metrics']:
        matching = [
            index for index, old in enumerate(previous)
            if _metric_key(old) == _metric_key(row)
            and old.get('unit', row['unit']) == row['unit']
            and old.get('basis', row['basis']) == row['basis']
        ]
        if len(matching) > 1:
            raise ValueError(f"Duplicate snapshot rows for {row['metric_name']} {row['period']}.")
        if matching:
            old = previous.pop(matching[0])
            if row['consensus'] is not None or old['consensus'] is None:
                old.update(consensus=row['consensus'], consensus_source=row['consensus_source'])
            merged.append(old)
        else:
            merged.append(row)
    return {**existing, **fresh, 'metrics': merged + previous}


def _exact_json_values(value):
    if isinstance(value, Decimal):
        # Keep ordinary numeric fields numeric, and preserve longer decimals as schema-valid strings.
        numeric = float(value)
        return numeric if Decimal(str(numeric)) == value else str(value)
    if isinstance(value, dict):
        return {key: _exact_json_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_exact_json_values(item) for item in value]
    return value


def _freeze_consensus(args, result):
    if args.as_of != local_today():
        raise ValueError('The local snapshot date changed during retrieval; rerun for the current day.')
    snapshot = _snapshot(args, result)
    output = Path(args.output)
    root = output.parent.resolve()
    target = root / CONSENSUS_FILE
    root.mkdir(parents=True, exist_ok=True)
    with write_lock(root / '.consensus-gap.lock', 'consensus snapshot'):
        if (root / 'run.json').exists():
            _, _, run = read_file(root, 'run.json')
            if not isinstance(run, dict) or str(run.get('symbol', '')).upper() != args.symbol:
                raise ValueError('Snapshot symbol must match the research directory run.json.')
        if target.exists() or target.is_symlink():
            _, _, existing = read_file(root, CONSENSUS_FILE, parse_float=Decimal)
            snapshot = _merge_snapshot(existing, snapshot)
        validate_consensus_gap(snapshot)
        save(target, _exact_json_values(snapshot))
    return target


def _fetch_with_cache(args, yf, cache):
    yf.set_tz_cache_location(str(cache))
    try:
        return fetch(args, yf)
    except Exception as exc:
        if dns_failure(exc):
            return dns_incomplete('yfinance')
        raise


def worker(args):
    if args.command == 'doctor':
        packages = {}
        for name in ('yfinance', 'pandas', 'numpy'):
            try:
                importlib.import_module(name)
                packages[name] = importlib.metadata.version(name)
            except (ImportError, OSError):
                packages[name] = None
        result = {'status': 'READY' if all(packages.values()) else 'INCOMPLETE',
                  'packages': packages, 'network_tested': False}
        return network_check(result, 'yfinance') if args.network else result
    try:
        import yfinance as yf
        versions = {name: importlib.metadata.version(name) for name in ('yfinance', 'pandas')}
    except (ImportError, OSError):
        return runtime_incomplete(args.command, 'DEPENDENCY_UNAVAILABLE', 'yfinance')
    if args.command == FREEZE:
        with TemporaryDirectory(prefix='berkshire-consensus-') as cache:
            result = _fetch_with_cache(args, yf, cache)
    else:
        cache = Path(args.workspace).resolve() / '.runtime/cache/yfinance'
        cache.mkdir(parents=True, exist_ok=True)
        result = _fetch_with_cache(args, yf, cache)
    result['package_versions'] = versions
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace', default='.')
    p.add_argument('--_worker', action='store_true', help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor').add_argument('--network', action='store_true', help='also check public Yahoo DNS')
    for command in MODES:
        s = sub.add_parser(command)
        s.add_argument('--symbol', required=True, type=str.upper)
        s.add_argument('--as-of', type=iso_date, default=local_today())
        s.add_argument('--output', required=True)
        if command == FREEZE:
            s.set_defaults(limit=200)
            continue
        s.add_argument('--limit', type=int, default=200)
        s.add_argument('--pre-session', type=iso_date)
        s.add_argument('--post-session', type=iso_date)
        s.add_argument('--timing-source')
    return p


def main():
    args = parser().parse_args()
    try:
        validate(args)
        if args._worker:
            # Never expose provider logs (cookies, headers or URLs) in protocol output.
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = worker(args)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
            return 0
        python, _ = runtime_config(args.workspace)
        result = query_worker(python, __file__, args.command, 180, 'PROVIDER_WORKER_FAILED')
        result.update(schema_version=1, accessed_at=datetime.now(timezone.utc).isoformat(),
                      query={k: v for k, v in vars(args).items() if k not in ('workspace', '_worker', 'output')},
                      scope='US earnings/consensus supplement only; primary filings and evidence audit remain required.')
        if args.command == 'doctor':
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == FREEZE:
            if result['status'] == 'FETCHED':
                output = _freeze_consensus(args, result)
                print(json.dumps({'status': 'FETCHED', 'snapshot': str(output)}, ensure_ascii=False))
                return 0
            error = result.get('error_code') or next(
                (item.get('error_code', 'CONSENSUS_DATA_UNAVAILABLE') for item in result.get('datasets', [])
                 if item['status'] != 'FETCHED'), 'CONSENSUS_DATA_UNAVAILABLE')
            print(json.dumps({'status': result['status'], 'error_code': error}, ensure_ascii=False))
            return 2
        else:
            path = persist(result, args.output)
            print(json.dumps({'status': result['status'], 'bundle': str(path),
                              'datasets': [{'name': x['name'], 'status': x['status']} for x in result.get('datasets', [])],
                              'error_code': result.get('error_code')}, ensure_ascii=False, indent=2))
        return 0 if result['status'] in ('READY', 'FETCHED') else 2
    except Exception as exc:
        # Internal errors are classified without printing credentials/provider diagnostics.
        detail = str(exc) if isinstance(exc, ValueError) and not args._worker else None
        print(json.dumps({'status': 'ERROR', 'error_code': type(exc).__name__, 'detail': detail}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
