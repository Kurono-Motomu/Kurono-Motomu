import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import update_github_cards as cards


class TestUpdateGithubCards(unittest.TestCase):
    def test_streaks_active_with_quiet_today(self):
        today = date(2026, 12, 27)
        days = {
            (today - timedelta(days=5)).isoformat(): 2,
            (today - timedelta(days=4)).isoformat(): 1,
            (today - timedelta(days=3)).isoformat(): 0,
            (today - timedelta(days=2)).isoformat(): 3,
            (today - timedelta(days=1)).isoformat(): 4,
            today.isoformat(): 0,
        }
        self.assertEqual(cards.streaks(days, today), (2, 2))

    def test_streaks_active_today(self):
        today = date(2026, 12, 27)
        days = {
            (today - timedelta(days=2)).isoformat(): 1,
            (today - timedelta(days=1)).isoformat(): 2,
            today.isoformat(): 5,
        }
        self.assertEqual(cards.streaks(days, today), (3, 3))

    def test_weekly_columns_length_and_sum(self):
        today = date(2026, 12, 27)
        days = {
            today.isoformat(): 3,
            (today - timedelta(days=1)).isoformat(): 2,
            (today - timedelta(days=7)).isoformat(): 4,
        }
        cols = cards.weekly_columns(days, today, weeks=52)
        self.assertEqual(len(cols), 52)
        self.assertEqual(cols[-1], 5)
        self.assertEqual(cols[-2], 4)

    def test_rpg_level_minimum_and_scaling(self):
        self.assertEqual(cards.rpg_level(0), 1)
        self.assertEqual(cards.rpg_level(416), 42)

    def test_month_labels_never_clip_right_edge(self):
        labels = cards.month_labels(date(2026, 12, 1), weeks=52, min_gap=4)
        self.assertTrue(all(col < 50 for col, _ in labels))

    def test_language_aggregations(self):
        repos = [
            {
                "primaryLanguage": {"name": "JavaScript"},
                "languages": {"edges": [{"size": 1000, "node": {"name": "JavaScript"}}, {"size": 500, "node": {"name": "CSS"}}]},
            },
            {
                "primaryLanguage": {"name": "Python"},
                "languages": {"edges": [{"size": 3000, "node": {"name": "Python"}}]},
            },
            {
                "primaryLanguage": {"name": "JavaScript"},
                "languages": {"edges": [{"size": 1500, "node": {"name": "JavaScript"}}]},
            },
        ]
        self.assertEqual(cards.count_languages_by_repo(repos), [("JavaScript", 2), ("Python", 1)])
        self.assertEqual(
            cards.count_languages_by_bytes(repos),
            [("Python", 3000), ("JavaScript", 2500), ("CSS", 500)],
        )

    def test_rendered_svgs_are_valid_xml(self):
        today = date(2026, 12, 27)
        days, repos = cards.mock_data(today)

        svg_profile = cards.render_profile_svg("Kurono-Motomu", days, today)
        svg_repo = cards.render_langs_svg("SKILLS // REPO", "BY REPO", cards.count_languages_by_repo(repos), mode="repo")
        svg_bytes = cards.render_langs_svg("SKILLS // CODE", "BY CODE", cards.count_languages_by_bytes(repos), mode="bytes")

        self.assertIn("LV.", svg_profile)
        self.assertIn("2 repos", svg_repo)
        self.assertIn("1 repo", svg_repo)

        for svg in (svg_profile, svg_repo, svg_bytes):
            root = ET.fromstring(svg)
            self.assertTrue(root.tag.endswith("svg"))

    def test_special_characters_are_escaped(self):
        svg = cards.render_langs_svg("TOP <LANGS>", "A & B", [("C++", 10), ("C#", 5)], mode="repo")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))


if __name__ == "__main__":
    unittest.main()
