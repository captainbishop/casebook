import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from qwen4 import score


class QwenReplyTests(unittest.TestCase):
    expected = {"verdict": "supported", "citations": ["E1"], "value": 3.91}

    def scored(self, text):
        key = [{"id": "net-buying", "expected": self.expected}]
        return score(key, [{"id": "net-buying", "raw": text}])

    def test_markdown_preserves_content_and_counts_separately_from_bare_json(self):
        raw = json.dumps(self.expected)
        for text, strict, form in ((raw, 1, "bare_json"), (f"```json\n{raw}\n```", 0, "fenced_json")):
            result = self.scored(text)
            self.assertEqual(result["all_three_correct"], 1)
            self.assertEqual(result["bare_json_and_all_three_correct"], strict)
            self.assertEqual(result["formats"][form], 1)

    def test_incorrect_citations_and_malformed_responses_still_fail(self):
        wrong = json.dumps({**self.expected, "citations": ["E2"]})
        result = self.scored(f"```json\n{wrong}\n```")
        self.assertFalse(result["details"][0]["citations"])
        self.assertEqual(result["all_three_correct"], 0)
        raw = json.dumps(self.expected)
        for text in ("Explanation before " + raw, raw + "\n" + raw, "```json\n" + raw):
            result = self.scored(text)
            self.assertEqual(result["all_three_correct"], 0)
            self.assertEqual(result["formats"]["invalid"], 1)
