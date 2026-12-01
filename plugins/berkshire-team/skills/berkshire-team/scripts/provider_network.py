"""DNS diagnostics for the established public data providers."""
import socket


HOSTS = {
    'edgartools': ('data.sec.gov', 'www.sec.gov'),
    'yfinance': ('query1.finance.yahoo.com', 'query2.finance.yahoo.com'),
}


def dns_probe(provider):
    results = {}
    for host in HOSTS[provider]:
        try:
            socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            results[host] = False
        else:
            results[host] = True
    return results


def network_check(result, provider):
    resolved = dns_probe(provider)
    return {
        **result, 'network_tested': True, 'dns_resolution': resolved,
        'status': result['status'] if all(resolved.values()) else 'INCOMPLETE',
        'warnings': ['System DNS only; this check does not test HTTPS, provider responses or proxies.'],
    }


def dns_failure(exc):
    # SEC and Yahoo expose resolver errors at different levels of the exception chain.
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, socket.gaierror) or type(exc).__name__ == 'DNSError':
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def dns_incomplete(provider):
    return {
        'status': 'INCOMPLETE', 'error_code': 'PROVIDER_DNS_UNAVAILABLE',
        'provider': provider, 'datasets': [], 'sources': [], 'network_tested': True,
        'warnings': ['The provider request hit a DNS resolution failure.'],
        'next_steps': ['Rerun the same request with an authorized network connection, '
                       'or read public issuer/SEC disclosures and separately verify market data.'],
    }
