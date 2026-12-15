import unittest

from scripts.evaluate_chat import CASES, validate_backend


class ChatEvaluationTests(unittest.TestCase):
    def test_cases_cover_bilingual_smoke_tasks(self):
        ids = {case_id for case_id, _, _ in CASES}
        languages = {language for _, _, language in CASES}
        self.assertEqual(languages, {"pt", "en"})
        self.assertTrue(
            {"pt_greeting", "en_greeting", "pt_math", "pt_accents", "pt_code", "en_code"}.issubset(ids)
        )

    def test_required_cuda_rejects_cpu_fallback(self):
        with self.assertRaisesRegex(RuntimeError, "started on CPU"):
            validate_backend({"backend": "CPU"}, True)

    def test_cuda_check_is_optional_for_cpu_models(self):
        validate_backend({"backend": "CPU"}, False)
        validate_backend({"backend": "CUDA"}, True)
