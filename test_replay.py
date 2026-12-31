import unittest

from build import page, read
from pipeline import demo
from replay import cases


class ReplayTest(unittest.TestCase):
    def test_fixture_decisions(self):
        items = cases()
        self.assertEqual(len(items), 16)
        self.assertEqual(len({item.title for item in items}), len(items))
        self.assertEqual(
            sum(item.worker_exit == 0 and item.expected != "pass" for item in items), 12
        )
        for item in items:
            with self.subTest(item.title):
                self.assertEqual(item.evaluate(item.verify_exit).route, item.expected)
                self.assertNotEqual(item.evaluate(None).route, "pass")
                self.assertEqual(item.evaluate(1).route, "block")

    def test_consistent_page(self):
        self.assertEqual(page(), read("index.html"))

    def test_wrong_artifact(self):
        build, review = demo(bad_artifact=True)
        self.assertEqual(build.worker_exit, 0)
        self.assertEqual(build.verify_exit, 1)
        self.assertEqual(build.route, "block")
        self.assertIsNone(review)

    def test_denied_review(self):
        build, review = demo(denied=True)
        self.assertEqual(build.route, "pass")
        self.assertEqual(review.route, "review")

    def test_advance(self):
        build, review = demo()
        self.assertEqual((build.route, review.route), ("pass", "pass"))
