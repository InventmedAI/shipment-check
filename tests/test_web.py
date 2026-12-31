import os

from django.test import Client, TestCase, override_settings


@override_settings(KEYCLOAK_ENABLED=False)
class WebTests(TestCase):
    def setUp(self):
        os.environ["INVENTMED_FIXTURES"] = "1"
        self.client = Client()

    def test_home_and_health(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/ready").status_code, 200)

    def test_empty_query(self):
        response = self.client.post("/run", {"query": ""})
        self.assertContains(response, "Введите запрос")

    def test_search_table(self):
        response = self.client.post("/run", {"query": "Шприц одноразовый 5 мл"})
        self.assertContains(response, "Шприц 5 мл")
        self.assertContains(response, "проверено")

    def test_export_after_empty_input(self):
        self.client.post("/run", {"query": "Шприц 5 мл"})
        self.assertIn("Шприц 5 мл", self.client.get("/export").content.decode())
        self.client.post("/run", {"query": ""})
        self.assertEqual(self.client.get("/export").content.decode().splitlines(), ["name,stable_id,status"])
