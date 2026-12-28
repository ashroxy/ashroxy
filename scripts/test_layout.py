#!/usr/bin/env python3
"""Layout regression tests for scripts/update_readme.py.

Run: python3 -m unittest discover -s scripts -p "test_*.py" -v
"""

import importlib.util
import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "update_readme", Path(__file__).resolve().parent / "update_readme.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

CONFIG = {
    "username": "ashroxy",
    "palette": {"primary": "2563EB", "accent": "0F766E", "accent2": "34D399", "bg": "0B1220"},
    "learning": ["Data Structures & Algorithms", "Cloud Fundamentals", "AI / ML"],
    "quotes": ["Ship small. Learn fast."],
}


def parse(svg: str) -> ET.Element:
    return ET.fromstring(svg)


class TestTextMetrics(unittest.TestCase):
    def test_est_width_grows(self):
        self.assertLess(gen._est_width("zenv", 13), gen._est_width("secret-santa-sorted", 13))

    def test_fit_never_exceeds_budget(self):
        out = gen._fit("Data Structures & Algorithms", 120, 13)
        self.assertLessEqual(gen._est_width(out, 13), 120)
        self.assertTrue(out.endswith("…"))

    def test_fit_keeps_short_text(self):
        self.assertEqual(gen._fit("zenv", 200, 13), "zenv")

    def test_dark_dots_get_ring(self):
        fill, stroke = gen._dot_color("232F3E")
        self.assertNotEqual(fill, "#232F3E")
        self.assertNotEqual(stroke, "none")
        fill, stroke = gen._dot_color("FF9900")
        self.assertEqual((fill, stroke), ("#FF9900", "none"))


class TestChips(unittest.TestCase):
    def test_chips_stay_inside_row(self):
        xml, nxt = gen._chips(
            [("Data Structures & Algorithms", None), ("secret-santa-sorted", "3178C6")],
            34, 100, 692)
        root = parse(f'<svg>{xml}</svg>')
        for rect in root.iter():
            if rect.tag.endswith("rect"):
                self.assertLessEqual(float(rect.get("x")) + float(rect.get("width")), 34 + 692 + 1)
        self.assertGreater(nxt, 100)

    def test_chips_wrap(self):
        _, nxt = gen._chips([(f"tool-{i}", "2563EB") for i in range(12)], 34, 100, 200)
        self.assertGreaterEqual(nxt - 100, 36 * 2)  # at least two rows


class TestStreaks(unittest.TestCase):
    def test_streaks_with_gap(self):
        today = datetime.now(timezone.utc).date()
        days = [(str(today - timedelta(days=d)), 1) for d in range(0, 3)]
        days += [(str(today - timedelta(days=d)), 1) for d in range(5, 9)]  # 4-day run, gap
        days += [(str(today - timedelta(days=10)), 0)]
        days = sorted(days)
        current, longest = gen.compute_streaks(days, datetime.now(timezone.utc))
        self.assertEqual((current, longest), (3, 4))


class TestCards(unittest.TestCase):
    def test_heatmap_legend_below_grid(self):
        today = datetime.now(timezone.utc).date()
        contrib = {"total": 42, "days": [(str(today - timedelta(days=i)), i % 5) for i in range(60)]}
        root = parse(gen.render_heatmap_svg(contrib))
        self.assertGreaterEqual(float(root.get("height")), 172)
        for el in root.iter():
            if el.tag.endswith("rect") and float(el.get("y", 0)) >= 156:
                self.assertLessEqual(float(el.get("y")) + float(el.get("height")), float(root.get("height")))

    def test_heatmap_month_labels_never_overlap_across_year_boundary(self):
        # Reproduce the late-December rolling window where Dec 28 (Sun) and Jan 4 (Sun)
        # sit in adjacent columns; check_svg previously failed with "'Dec' x 'Jan'".
        start = datetime(2025, 12, 28, tzinfo=timezone.utc).date()
        days = [(str(start + timedelta(days=i)), i % 5) for i in range(366)]
        svg = gen.render_heatmap_svg({"total": 123, "days": days})
        root = parse(svg)
        labels = sorted(
            (float(el.get("x")), "".join(el.itertext()).strip())
            for el in root.iter()
            if el.tag.endswith("text") and float(el.get("y", 0)) == 44.0
        )
        self.assertEqual(labels[0][1], "Jan")
        for (x1, t1), (x2, _) in zip(labels, labels[1:]):
            self.assertGreater(x2 - (x1 + gen._est_width(t1, 11)), 0)
        # Legend "Less" label must end before the first legend swatch starts.
        less_x = next(float(el.get("x")) for el in root.iter()
                      if el.tag.endswith("text") and "".join(el.itertext()).strip() == "Less")
        first_swatch_x = min(float(el.get("x")) for el in root.iter()
                             if el.tag.endswith("rect") and float(el.get("y", 0)) == 156.0)
        self.assertLess(less_x + gen._est_width("Less", 11), first_swatch_x)

    def test_pulse_long_repo_name_fits(self):
        user = {"followers": 8, "public_repos": 7, "created_at": "2026-02-07T04:20:55Z"}
        repos = [{"name": "a-very-long-repository-name", "stargazers_count": 3,
                  "pushed_at": "2026-12-23T09:00:00Z"}]
        root = parse(gen.render_pulse_svg(user, repos, 100, datetime.now(timezone.utc)))
        self.assertLessEqual(float(root.get("width")), 760)
        for el in root.iter():
            if el.tag.endswith("text") and "a-very" in "".join(el.itertext()):
                # left-aligned slot: must not run past the card
                self.assertLessEqual(float(el.get("x")) + gen._est_width("".join(el.itertext()).strip(), 26), 760)

    def test_empty_language_and_stack_are_valid_cards(self):
        for svg in (gen.render_language_svg(Counter(), datetime.now(timezone.utc)),
                    gen.render_stack_svg({"stack": {}, "topics": Counter()}, Counter())):
            root = parse(svg)
            self.assertTrue(svg.strip())

    def test_about_sections_never_collide(self):
        user = {"name": "M ASHWIN", "bio": "Tagline here\r\nCSE @ University\r\nExploring AI & systems",
                "created_at": "2026-02-07T04:20:55Z"}
        ranked = [{"name": "zenv", "language": "TypeScript", "html_url": "https://x"}]
        stack = {"languages": {"typescript": ("TypeScript", "3178C6", "", 2)}}
        root = parse(gen.render_about_svg(user, CONFIG, ranked, stack, 100))
        left_texts = sorted(
            (float(el.get("y")), "".join(el.itertext()).strip())
            for el in root.iter() if el.tag.endswith("text") and float(el.get("x", 0)) <= 40)
        for (y1, _), (y2, _) in zip(left_texts, left_texts[1:]):
            self.assertGreaterEqual(y2 - y1, 18, f"section texts collide: {y1} -> {y2}")


if __name__ == "__main__":
    unittest.main()
