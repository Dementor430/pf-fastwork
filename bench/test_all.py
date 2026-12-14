import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import variants

spec = importlib.util.spec_from_file_location("bench_all", Path(__file__).with_name("all.py"))
bench_all = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench_all)


class OptionsTest(unittest.TestCase):
    def test_defaults_are_offline_and_small_enough_for_any_checkout(self):
        options = bench_all.parse_options([])
        self.assertEqual(options.runs, 3)
        self.assertEqual(options.jobs, ["model", "small"])
        self.assertFalse(options.huge)
        self.assertIsNone(options.hf_repo)
        self.assertIsNone(options.port)

    def test_default_bench_dir_is_outside_the_repository(self):
        bench_dir = Path(bench_all.parse_options([]).bench_dir).resolve()
        self.assertNotIn(Path(bench_all.__file__).resolve().parent.parent, [bench_dir, *bench_dir.parents])

    def test_local_jobs_are_served_without_tls_unless_asked(self):
        self.assertFalse(bench_all.parse_options([]).tls)
        self.assertTrue(bench_all.parse_options(["--tls"]).tls)

    def test_jobs_none_runs_no_local_job(self):
        self.assertEqual(bench_all.parse_options(["--jobs", "none"]).jobs, [])

    def test_unknown_job_is_rejected(self):
        with self.assertRaises(SystemExit):
            bench_all.parse_options(["--jobs", "model,enormous"])

    def test_runs_must_be_positive(self):
        with self.assertRaises(SystemExit):
            bench_all.parse_options(["--runs", "0"])

    def test_huge_flag_adds_the_single_large_file_job(self):
        options = bench_all.parse_options(["--huge", "--huge-gib", "24", "--jobs", "model"])
        self.assertEqual([j.name for j in bench_all.local_jobs(options)], ["model", "huge"])
        self.assertEqual(bench_all.local_jobs(options)[1].total_bytes, 24 << 30)

    def test_huge_job_below_twenty_gib_is_rejected(self):
        with self.assertRaises(SystemExit):
            bench_all.parse_options(["--huge", "--huge-gib", "4"])


class RunStepTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.log = Path(self._dir.name) / "step.log"
        self.step = variants.Step(2, "model", variants.Variant("fake", "bench.py", ("full", "1"), reference=True))

    def tearDown(self):
        self._dir.cleanup()

    def run_python(self, code):
        return bench_all.run_step(self.step, [sys.executable, "-c", code], {}, self.log, {"cpu_model": "c"})

    def test_each_result_line_becomes_a_record_with_context(self):
        records = self.run_python(
            "print('RESULT {\"metric\": \"build\", \"mb_per_s\": 90.0, \"cpu_s\": 1.0, \"infohash\": \"ab\"}')"
        )
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(
            {k: record[k] for k in ("type", "job", "variant", "run", "status", "reference", "metric", "mb_per_s", "cpu_model")},
            {
                "type": "run", "job": "model", "variant": "fake", "run": 2, "status": "ok", "reference": True,
                "metric": "build", "mb_per_s": 90.0, "cpu_model": "c",
            },
        )

    def test_crash_is_a_failed_record_that_points_at_the_log(self):
        records = self.run_python("import sys; print('boom', file=sys.stderr); sys.exit(3)")
        self.assertEqual([(r["status"], r["exit_code"], r["log"]) for r in records], [("failed", 3, str(self.log))])
        self.assertIn("boom", self.log.read_text())

    def test_results_before_a_crash_do_not_count(self):
        records = self.run_python("import sys; print('RESULT {\"metric\": \"build\", \"mb_per_s\": 1}'); sys.exit(1)")
        self.assertEqual([r["status"] for r in records], ["failed"])

    def test_clean_exit_without_results_is_a_failure(self):
        self.assertEqual([r["status"] for r in self.run_python("pass")], ["failed"])


if __name__ == "__main__":
    unittest.main()
