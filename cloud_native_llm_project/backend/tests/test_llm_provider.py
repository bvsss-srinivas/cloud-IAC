import unittest

from app.core.config import Settings


class LlmProviderTest(unittest.TestCase):
    def test_groq_configuration_takes_precedence_and_uses_correct_pricing(self):
        settings = Settings(
            groq_api_key="  Bearer gsk_test_key  ",
            xai_api_key="xai_test_key",
            groq_model="openai/gpt-oss-20b",
        )
        self.assertEqual(settings.llm_provider, "Groq")
        self.assertEqual(settings.llm_api_key, "gsk_test_key")
        self.assertEqual(settings.llm_base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(settings.llm_model, "openai/gpt-oss-20b")
        self.assertEqual(settings.llm_prices, (0.075, 0.30))

    def test_provider_chain_honors_configured_order(self):
        settings = Settings(
            groq_api_key="gsk_primary",
            openai_api_key="sk_backup",
            gemini_api_key="gemini_backup",
            llm_provider_order="openai,gemini,groq",
        )
        self.assertEqual([p["id"] for p in settings.llm_providers], ["openai", "gemini", "groq"])
        self.assertEqual(settings.llm_provider, "OpenAI")


if __name__ == "__main__":
    unittest.main()
