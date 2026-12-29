import os
import unittest

from inventmed import InventMed
from inventmed.errors import NotFound, Unavailable


class SdkFixtureTests(unittest.TestCase):
    def setUp(self):
        os.environ["INVENTMED_FIXTURES"] = "1"
        os.environ.pop("PLATFORM_BASE_URL", None)
        self.med = InventMed.from_env()

    def test_search_returns_candidate(self):
        payload = self.med.selection.search(query_text="Шприц одноразовый 5 мл")
        self.assertEqual(payload["candidates"][0]["name"], "Шприц 5 мл")
        self.assertEqual(payload["request_id"], "demo-search-1")

    def test_empty_search(self):
        payload = self.med.selection.search(query_text="")
        self.assertEqual(payload["candidates"], [])

    def test_missing_notice(self):
        with self.assertRaises(NotFound):
            self.med.eis.notice("missing")

    def test_unavailable_notice(self):
        with self.assertRaises(Unavailable):
            self.med.eis.notice("__unavailable__")

    def test_internal_host_rejected(self):
        os.environ["INVENTMED_FIXTURES"] = "0"
        os.environ["PLATFORM_BASE_URL"] = "http://ru:8102"
        with self.assertRaises(Exception):
            InventMed.from_env()
