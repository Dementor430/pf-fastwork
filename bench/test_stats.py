import unittest

import stats


class SummarizeTest(unittest.TestCase):
    def test_odd_count_uses_middle_value(self):
        self.assertEqual(stats.summarize([95.0, 88.0, 90.0]), stats.Summary(runs=3, median=90.0, low=88.0, high=95.0))

    def test_even_count_averages_the_two_middle_values(self):
        self.assertEqual(stats.summarize([1.0, 2.0, 4.0, 10.0]).median, 3.0)

    def test_single_value(self):
        self.assertEqual(stats.summarize([7.5]), stats.Summary(runs=1, median=7.5, low=7.5, high=7.5))

    def test_no_values_is_an_error(self):
        with self.assertRaises(ValueError):
            stats.summarize([])


class SpreadPercentTest(unittest.TestCase):
    def test_spread_is_range_relative_to_median(self):
        self.assertAlmostEqual(stats.summarize([88.0, 90.0, 97.0]).spread_percent, 10.0)

    def test_zero_median_has_zero_spread(self):
        self.assertEqual(stats.summarize([0.0, 0.0]).spread_percent, 0.0)


if __name__ == "__main__":
    unittest.main()
