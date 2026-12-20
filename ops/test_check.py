import gzip
import ssl
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError
from urllib.request import Request

from ops import check


@patch("ops.check.sleep")
@patch("ops.check.urlopen")
class DownloadTests(unittest.TestCase):
    req = Request("https://example.org/assets/index.js")

    def test_timeout_then_compressed_response(self, fetch, sleep):
        handle = MagicMock()
        response = handle.__enter__.return_value
        response.url = self.req.full_url
        response.headers = {"Content-Encoding":"gzip"}
        response.read.return_value = gzip.compress(b"complete")
        fetch.side_effect = [TimeoutError(), URLError(TimeoutError()), handle]
        self.assertEqual(check.download(self.req, None)[1], b"complete")
        self.assertEqual(sleep.call_count, 2)

    def test_read_timeout_is_bounded(self, fetch, sleep):
        response = fetch.return_value.__enter__.return_value
        response.url = self.req.full_url
        response.read.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            check.download(self.req, None)
        self.assertEqual(fetch.call_count, 3)

    def test_certificate_error_and_post_are_not_retried(self, fetch, sleep):
        fetch.side_effect = URLError(ssl.SSLCertVerificationError())
        with self.assertRaises(URLError):
            check.download(self.req, None)
        fetch.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            check.download(Request(self.req.full_url, method="POST"), None)
        sleep.assert_not_called()
