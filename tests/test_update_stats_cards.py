import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import update_stats_cards as cards


METRICS = {"stars": 1, "commits": 2, "prs": 3, "contribs": 4}
VALID_SVG = b'''<svg xmlns="http://www.w3.org/2000/svg">
  <title>Stats</title><style>.stat { font-size:12px; }</style>
  <g data-testid="card-title"/><g data-testid="main-card-body"/>
  <g data-testid="github-rank-icon"><path fill="#000"/></g>
  <g data-testid="rank-circle"><circle/></g>
  <text data-testid="stars">0</text><text data-testid="commits">0</text>
  <text data-testid="prs">0</text><text data-testid="contribs">0</text>
</svg>'''


def http_error(status):
    return HTTPError("https://example.test/card.svg", status, "unavailable", {}, None)


class UpdateStatsCardsTests(unittest.TestCase):
    def test_retries_temporary_http_failure_then_returns_svg(self):
        with (
            patch.object(cards, "urlopen", side_effect=[http_error(503), io.BytesIO(VALID_SVG)]) as open_url,
            patch.object(cards.time, "sleep") as sleep,
        ):
            result = cards.fetch_card_svg("https://example.test/card.svg")

        self.assertIn("<svg", result)
        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_permanent_provider_outage_is_bounded(self):
        with (
            patch.object(cards, "urlopen", side_effect=http_error(503)) as open_url,
            patch.object(cards.time, "sleep"),
        ):
            with self.assertRaises(cards.CardUnavailable):
                cards.fetch_card_svg("https://example.test/card.svg")

        self.assertEqual(open_url.call_count, cards.MAX_FETCH_ATTEMPTS)

    def test_unavailable_card_preserves_existing_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets = root / "assets"
            assets.mkdir()
            target = assets / "stats-dark.svg"
            target.write_text("existing card", encoding="utf-8")
            with (
                patch.object(cards, "ROOT", root),
                patch.object(cards, "fetch_card_svg", side_effect=cards.CardUnavailable("503")),
            ):
                cards.refresh_card("dark", cards.THEMES["dark"], METRICS)

            self.assertEqual(target.read_text(encoding="utf-8"), "existing card")

    def test_malformed_or_incomplete_svg_preserves_existing_card(self):
        for svg in ("<svg>", "<svg xmlns='http://www.w3.org/2000/svg'/>"):
            with self.subTest(svg=svg), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                assets = root / "assets"
                assets.mkdir()
                target = assets / "stats-dark.svg"
                target.write_text("existing card", encoding="utf-8")
                with (
                    patch.object(cards, "ROOT", root),
                    patch.object(cards, "fetch_card_svg", return_value=svg),
                ):
                    cards.refresh_card("dark", cards.THEMES["dark"], METRICS)

                self.assertEqual(target.read_text(encoding="utf-8"), "existing card")

    def test_non_transient_http_error_is_not_retried_or_swallowed(self):
        with patch.object(cards, "urlopen", side_effect=http_error(404)) as open_url:
            with self.assertRaises(HTTPError):
                cards.fetch_card_svg("https://example.test/card.svg")

        open_url.assert_called_once()


if __name__ == "__main__":
    unittest.main()
