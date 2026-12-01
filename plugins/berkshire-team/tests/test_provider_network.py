import socket
import ssl
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from provider_network import dns_failure, dns_incomplete, network_check


class ProviderNetworkTests(unittest.TestCase):
    def test_offline_doctor_retains_runtime_diagnostics(self):
        with patch('provider_network.socket.getaddrinfo', side_effect=socket.gaierror(8, 'no name')):
            result = network_check({'status': 'READY', 'packages': {'provider': '1'}}, 'edgartools')
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertEqual(result['dns_resolution'], {'data.sec.gov': False, 'www.sec.gov': False})
        self.assertEqual(result['packages'], {'provider': '1'})

    def test_dns_success_does_not_turn_missing_dependencies_into_ready(self):
        with patch('provider_network.socket.getaddrinfo', return_value=[object()]):
            result = network_check({'status': 'INCOMPLETE'}, 'yfinance')
        self.assertEqual(result['status'], 'INCOMPLETE')
        self.assertTrue(all(result['dns_resolution'].values()))

    def test_wrapped_provider_connect_error_requires_dns_in_cause_chain(self):
        ConnectError = type('ConnectError', (Exception,), {})
        err = ConnectError('sensitive provider details')
        self.assertFalse(dns_failure(err))
        err.__cause__ = ConnectError('another wrapper')
        err.__cause__.__cause__ = socket.gaierror(8, 'no name')
        self.assertTrue(dns_failure(err))
        self.assertNotIn('sensitive', str(dns_incomplete('edgartools')))

    def test_explicit_dns_error_is_identified_without_probing(self):
        DNSError = type('DNSError', (Exception,), {})
        outer = RuntimeError('wrapper')
        outer.__cause__ = DNSError()
        with patch('provider_network.socket.getaddrinfo') as lookup:
            self.assertTrue(dns_failure(outer))
        lookup.assert_not_called()

    def test_tls_cause_is_not_reclassified_as_dns(self):
        ConnectError = type('ConnectError', (Exception,), {})
        outer = ConnectError('generic wrapper')
        outer.__cause__ = ssl.SSLCertVerificationError('invalid certificate')
        with patch('provider_network.socket.getaddrinfo', side_effect=socket.gaierror(8, 'offline')) as lookup:
            self.assertFalse(dns_failure(outer))
        lookup.assert_not_called()
