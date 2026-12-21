import unittest

from router import extract_urls, message_title


class UrlExtractionTests(unittest.TestCase):
    def test_extracts_and_deduplicates_http_urls(self):
        text = "Read https://example.com/a, then https://example.com/a and http://example.org."
        self.assertEqual(
            extract_urls(text, 5),
            ["https://example.com/a", "http://example.org"],
        )

    def test_ignores_non_http_schemes(self):
        self.assertEqual(extract_urls("ftp://example.com and https://example.com", 5), ["https://example.com"])

    def test_respects_limit(self):
        text = "https://a.example https://b.example https://c.example"
        self.assertEqual(len(extract_urls(text, 2)), 2)

    def test_title_removes_urls_and_collapses_whitespace(self):
        urls = ["https://example.com"]
        self.assertEqual(message_title("  Read   this https://example.com please ", urls), "Read this please")


if __name__ == "__main__":
    unittest.main()
