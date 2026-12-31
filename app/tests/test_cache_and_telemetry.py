"""Testes unitários de isolamento de chave do cache (INC-01), detecção pessoal (INC-02) e telemetria (INC-06)."""

import unittest
from unittest import mock

from assistant import cache, config, hr, telemetry


class TestCacheAndTelemetry(unittest.TestCase):
    def test_exact_key_isolates_tenants_and_normalizes_question(self):
        k_estrela_1 = cache.exact_key("estrela", "Qual o valor do vale-refeição?")
        k_estrela_2 = cache.exact_key("estrela", "  qual   o valor do vale-refeição? ")
        k_boreal = cache.exact_key("boreal", "Qual o valor do vale-refeição?")

        self.assertEqual(k_estrela_1, k_estrela_2)
        self.assertNotEqual(k_estrela_1, k_boreal)

    def test_personal_question_detection(self):
        self.assertTrue(hr.is_personal("Quantos dias de férias eu tenho?"))
        self.assertTrue(hr.is_personal("Quais são os meus benefícios ativos?"))
        self.assertFalse(hr.is_personal("Qual o valor do vale-refeição?"))

    def test_capture_content_depends_only_on_app_env(self):
        with mock.patch.object(config, "APP_ENV", "production"):
            self.assertFalse(telemetry.capture_content_enabled())
        with mock.patch.object(config, "APP_ENV", "development"):
            self.assertTrue(telemetry.capture_content_enabled())
        with mock.patch.object(config, "APP_ENV", "DEVELOPMENT"):
            self.assertTrue(telemetry.capture_content_enabled())


if __name__ == "__main__":
    unittest.main()
