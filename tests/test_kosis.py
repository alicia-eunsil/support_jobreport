import unittest
from unittest.mock import Mock, patch

import requests

from src.config import SOURCES
from src.kosis import KosisClient
from src.models import DataError


class KosisClientTests(unittest.TestCase):
    def test_timeout_does_not_leak_key_or_url(self):
        client = KosisClient("test-secret-value")
        client._session.get = Mock(side_effect=requests.Timeout("https://example.com?apiKey=test-secret-value"))
        with self.assertRaises(DataError) as context:
            client.metadata(SOURCES["resident"], "ITM")
        self.assertNotIn("test-secret-value", str(context.exception))
        self.assertNotIn("https://", str(context.exception))

    def test_api_error_and_non_json_handled(self):
        for payload in [{"err": "10", "errMsg": "sensitive detail"}, [{"err": "10"}]]:
            client = KosisClient("test-key")
            response = Mock(status_code=200)
            response.json.return_value = payload
            client._session.get = Mock(return_value=response)
            with self.assertRaisesRegex(DataError, "KOSIS 10"):
                client.metadata(SOURCES["resident"], "ITM")
        response.json.side_effect = ValueError("html")
        with self.assertRaises(DataError):
            client.metadata(SOURCES["resident"], "ITM")

    def test_no_data_is_empty_not_error(self):
        client = KosisClient("test-key")
        response = Mock(status_code=200)
        response.json.return_value = {"err": "30"}
        client._session.get = Mock(return_value=response)
        self.assertEqual(client.metadata(SOURCES["resident"], "ITM")[0], [])

    def test_disallowed_parameter_rejected_before_network(self):
        client = KosisClient("test-key")
        client._session.get = Mock()
        with self.assertRaises(DataError):
            client.data(SOURCES["resident"], {"tblId": "arbitrary"})
        client._session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
