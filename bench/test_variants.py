import unittest

import variants


class CatalogTest(unittest.TestCase):
    def test_names_are_unique(self):
        names = [v.name for v in variants.VARIANTS]
        self.assertEqual(len(names), len(set(names)))

    def test_baseline_rows_of_the_tracking_issue_are_present(self):
        names = {v.name for v in variants.VARIANTS}
        self.assertLessEqual(
            {
                "stock threads=1",
                "stock threads=4",
                "stock stream only",
                "prototype hashlib workers=2",
                "prototype openssl workers=2",
                "prototype hashlib workers=16",
                "prototype resumable workers=2",
                "prototype native workers=2",
                "micro",
                "source ceiling",
            },
            names,
        )

    def test_progress_bar_is_measured_on_and_off(self):
        by_name = {v.name: v for v in variants.VARIANTS}
        self.assertEqual(by_name["stock threads=1 tqdm to /dev/null"].env, {"BENCH_TQDM": "1"})
        self.assertEqual(by_name["stock threads=1"].env, {})

    def test_only_stock_builds_are_the_reference(self):
        self.assertEqual(
            {v.name for v in variants.VARIANTS if v.reference},
            {"stock threads=1", "stock threads=1 tqdm to /dev/null", "stock threads=4", "stock threads=4 tqdm to /dev/null"},
        )

    def test_native_pipeline_is_measured_at_every_worker_count_of_issue_4(self):
        rows = [v for v in variants.VARIANTS if v.name.startswith("native workers=")]
        self.assertEqual([v.name for v in rows], [f"native workers={workers}" for workers in (1, 2, 4, 8, 16)])
        self.assertEqual([v.args for v in rows], [("1",), ("2",), ("4",), ("8",), ("16",)])
        self.assertTrue(all(v.native and v.script == "bench_native.py" and not v.reference for v in rows))

    def test_micro_needs_no_job(self):
        self.assertEqual([v.name for v in variants.VARIANTS if not v.uses_job], ["micro"])


class SelectTest(unittest.TestCase):
    def test_no_patterns_selects_everything(self):
        self.assertEqual(variants.select([]), list(variants.VARIANTS))

    def test_substring_selects_in_catalog_order(self):
        self.assertEqual(
            [v.name for v in variants.select(["workers=2", "stream"])],
            [
                "stock stream only",
                "prototype hashlib workers=2",
                "prototype openssl workers=2",
                "prototype resumable workers=2",
                "prototype native workers=2",
                "native workers=2",
            ],
        )

    def test_glob_must_match_whole_name(self):
        self.assertEqual([v.name for v in variants.select(["stock threads=?"])], ["stock threads=1", "stock threads=4"])

    def test_pattern_matching_nothing_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "rust"):
            variants.select(["rust"])


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.build = variants.Variant("build", "bench.py", ("full", "1"))
        self.stream = variants.Variant("stream", "bench.py", ("stream",))
        self.micro = variants.Variant("micro", "bench.py", ("micro",), uses_job=False)

    def names(self, steps):
        return [(s.run, s.job, s.variant.name) for s in steps]

    def test_rounds_interleave_variants_so_drift_hits_all_of_them(self):
        steps = variants.schedule(["model"], [self.build, self.stream], runs=2)
        self.assertEqual({(s.run, s.variant.name) for s in steps}, {(1, "build"), (1, "stream"), (2, "build"), (2, "stream")})
        self.assertEqual([s.run for s in steps], [1, 1, 2, 2])

    def test_each_round_starts_one_variant_later(self):
        third = variants.Variant("third", "bench.py", ("x",))
        steps = variants.schedule(["model"], [self.build, self.stream, third], runs=4)
        self.assertEqual(
            [s.variant.name for s in steps],
            ["build", "stream", "third", "stream", "third", "build", "third", "build", "stream", "build", "stream", "third"],
        )

    def test_job_variants_run_on_every_job_and_jobless_ones_once_per_round(self):
        steps = variants.schedule(["model", "small"], [self.build, self.micro], runs=1)
        self.assertEqual(self.names(steps), [(1, "model", "build"), (1, "small", "build"), (1, "-", "micro")])

    def test_without_jobs_only_jobless_variants_run(self):
        steps = variants.schedule([], [self.build, self.micro], runs=2)
        self.assertEqual(self.names(steps), [(1, "-", "micro"), (2, "-", "micro")])


class CommandTest(unittest.TestCase):
    def test_command_runs_the_script_in_the_pinned_uv_environment(self):
        variant = variants.Variant("x", "bench.py", ("full", "4"))
        self.assertEqual(
            variant.command("/repo/bench"),
            [
                "uv", "run", "--no-project", "--managed-python", "-p", "3.13",
                "--with-requirements", "/repo/bench/requirements.txt",
                "python", "/repo/bench/bench.py", "full", "4",
            ],
        )

    def test_native_variant_installs_this_project_into_the_worker_environment(self):
        by_name = {v.name: v for v in variants.VARIANTS}
        self.assertEqual(
            by_name["prototype native workers=2"].command("/repo/bench"),
            [
                "uv", "run", "--no-project", "--managed-python", "-p", "3.13",
                "--with-requirements", "/repo/bench/requirements.txt",
                "--with-editable", "/repo",
                "python", "/repo/bench/bench_fast.py", "speed", "native", "2",
            ],
        )


if __name__ == "__main__":
    unittest.main()
