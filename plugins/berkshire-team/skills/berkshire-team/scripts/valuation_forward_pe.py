"""Value common equity per share from aligned normalized forward P/E multiples."""

from statistics import median

ALIGNMENT_FIELDS = ('market_as_of', 'forecast_start', 'forecast_end', 'basis')
TARGET_NUMBERS = ('normalized_net_income_to_common', 'diluted_shares')
PEER_NUMBERS = ('price', 'forward_eps')
FIELDS = ('target_id', *ALIGNMENT_FIELDS, *TARGET_NUMBERS, 'peers')


def calculate(entry, label, as_of):
    # The caller supplies common field validation and the Decimal context.
    from valuation_methods import _currency, _decimal, _fields, _forward_alignment, _ids, _records, _text

    alignment = _forward_alignment(entry, label, as_of)
    target = _text(entry['target_id'], f'{label}.target_id')
    earnings = _decimal(entry['normalized_net_income_to_common'],
                        f'{label}.normalized_net_income_to_common', positive=True)
    shares = _decimal(entry['diluted_shares'], f'{label}.diluted_shares', positive=True)
    target_eps = earnings / shares

    seen = {target.casefold()}
    evidence_ids = []
    peer_results = []
    multiples = []
    peer_fields = ('id', *ALIGNMENT_FIELDS, 'currency', *PEER_NUMBERS, 'evidence_ids')
    for index, row in enumerate(_records(entry['peers'], f'{label}.peers')):
        peer = f'{label}.peers/{index}'
        _fields(row, peer, peer_fields)
        identifier = _text(row['id'], f'{peer}.id')
        if identifier.casefold() in seen:
            raise ValueError(f'{peer} duplicates the target or another peer')
        seen.add(identifier.casefold())
        if _forward_alignment(row, peer, as_of) != alignment:
            raise ValueError(f'{peer} must match the P/E market date, forecast period and basis')
        _currency(row['currency'], f'{peer}.currency')
        price = _decimal(row['price'], f'{peer}.price', positive=True)
        eps = _decimal(row['forward_eps'], f'{peer}.forward_eps', positive=True)
        multiple = price / eps
        ids = _ids(row, peer)
        evidence_ids.extend(ids)
        multiples.append(multiple)
        peer_results.append({'id': identifier, 'multiple': str(multiple), 'evidence_ids': ids})

    low, midpoint, high = min(multiples), median(multiples), max(multiples)
    return {
        **{key: entry[key] for key in ALIGNMENT_FIELDS},
        'target_eps': str(target_eps),
        'peer_multiples': peer_results,
        'peer_count': len(multiples),
        'single_peer': len(multiples) == 1,
        'min_multiple': str(low),
        'median_multiple': str(midpoint),
        'max_multiple': str(high),
        'per_share_low': str(low * target_eps),
        'per_share': str(midpoint * target_eps),
        'per_share_high': str(high * target_eps),
    }, evidence_ids


def numeric_paths(entry):
    """Expose each quantitative input for the delivery evidence check."""
    return {
        *(f'/{key}' for key in TARGET_NUMBERS),
        *(f'/peers/{index}/{key}' for index in range(len(entry['peers'])) for key in PEER_NUMBERS),
    }
