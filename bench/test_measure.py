import json
import tempfile
import unittest
from pathlib import Path

import measure
import results

GIB = 1 << 30


class LoadJobTest(unittest.TestCase):
    def test_default_is_the_four_gib_baseline_job(self):
        job = measure.load_job({})
        self.assertEqual(job["repoId"], "org/model")
        self.assertEqual(job["files"], [{"path": "a.bin", "size": 3 * GIB}, {"path": "b.bin", "size": GIB}])

    def test_job_file_from_environment_wins(self):
        payload = {"repoId": "org/x", "revision": "r", "leaseId": "bench", "files": [{"path": "f", "size": 1}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "job.json"
            path.write_text(json.dumps(payload))
            self.assertEqual(measure.load_job({"BENCH_JOB": str(path)}), payload)


class ResultLineTest(unittest.TestCase):
    def test_line_round_trips_through_the_harness_parser(self):
        line = measure.result_line("build", size=4 * GIB, wall_s=10.0, cpu_s=12.5, infohash="ab" * 20)
        (record,) = results.parse(f"noise\n{line}\n")
        self.assertEqual(record["metric"], "build")
        self.assertEqual(record["bytes"], 4 * GIB)
        self.assertEqual(record["wall_s"], 10.0)
        self.assertEqual(record["cpu_s"], 12.5)
        self.assertAlmostEqual(record["mb_per_s"], 429.4967296)
        self.assertEqual(record["infohash"], "ab" * 20)

    def test_megabytes_are_decimal_like_the_tracking_issue(self):
        record = results.parse(measure.result_line("x", size=90_000_000, wall_s=1.0, cpu_s=0.0))[0]
        self.assertEqual(record["mb_per_s"], 90.0)
        self.assertIsNone(record["infohash"])


class StopwatchTest(unittest.TestCase):
    def test_measures_wall_and_cpu_of_the_block_only(self):
        sum(range(200000))
        with measure.Stopwatch() as watch:
            pass
        self.assertGreaterEqual(watch.wall_s, 0.0)
        self.assertLess(watch.wall_s, 0.5)
        self.assertLess(watch.cpu_s, 0.5)


if __name__ == "__main__":
    unittest.main()
