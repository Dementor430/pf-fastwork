import unittest

import results

A, B = "a" * 40, "b" * 40


def run(variant, mb, infohash=None, reference=False, job="model", metric="build", status="ok", cpu=1.0):
    if status == "failed":
        return {"job": job, "variant": variant, "metric": "-", "status": "failed", "reference": reference}
    return {
        "job": job, "variant": variant, "metric": metric, "status": status, "reference": reference,
        "mb_per_s": mb, "cpu_s": cpu, "infohash": infohash,
    }


class ParseTest(unittest.TestCase):
    def test_only_result_lines_are_parsed(self):
        out = 'noise\nRESULT {"metric": "build", "mb_per_s": 90.5}\nfull threads=1: 1 s\nRESULT {"metric": "x"}\n'
        self.assertEqual(results.parse(out), [{"metric": "build", "mb_per_s": 90.5}, {"metric": "x"}])

    def test_no_result_lines(self):
        self.assertEqual(results.parse("Traceback\n"), [])


class SummarizeTest(unittest.TestCase):
    def test_runs_are_grouped_with_median_and_range(self):
        rows = results.summarize([run("stock", 88, A, True), run("stock", 95, A, True), run("stock", 90, A, True)])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row.job, row.variant, row.metric), ("model", "stock", "build"))
        self.assertEqual((row.speed.runs, row.speed.median, row.speed.low, row.speed.high), (3, 90, 88, 95))
        self.assertEqual(row.failed, 0)

    def test_rows_keep_first_seen_order(self):
        rows = results.summarize([run("b", 1), run("a", 1), run("b", 2)])
        self.assertEqual([r.variant for r in rows], ["b", "a"])

    def test_metrics_of_one_variant_are_separate_rows(self):
        rows = results.summarize([run("micro", 1, metric="sha1", job="-"), run("micro", 2, metric="sha256", job="-")])
        self.assertEqual([r.metric for r in rows], ["sha1", "sha256"])

    def test_cpu_seconds_are_the_median(self):
        rows = results.summarize([run("s", 1, cpu=10.0), run("s", 1, cpu=30.0), run("s", 1, cpu=11.0)])
        self.assertEqual(rows[0].cpu_s, 11.0)

    def test_failed_run_is_counted_on_the_row_of_its_variant(self):
        rows = results.summarize([run("s", 500), run("s", None, status="failed"), run("s", 100)])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].metric, rows[0].speed.runs, rows[0].speed.median, rows[0].failed), ("build", 2, 300, 1))

    def test_failed_run_is_counted_on_every_metric_row_of_its_variant(self):
        rows = results.summarize([
            run("micro", 1, metric="sha1", job="-"), run("micro", 2, metric="sha256", job="-"),
            run("micro", None, status="failed", job="-"),
        ])
        self.assertEqual([(r.metric, r.failed) for r in rows], [("sha1", 1), ("sha256", 1)])

    def test_failure_of_another_variant_or_job_is_not_counted(self):
        rows = results.summarize([run("a", 1), run("b", None, status="failed"), run("a", None, status="failed", job="small")])
        self.assertEqual([(r.job, r.variant, r.failed) for r in rows], [("model", "a", 0), ("model", "b", 1), ("small", "a", 1)])

    def test_variant_with_only_failures_has_no_speed(self):
        rows = results.summarize([run("s", None, status="failed")])
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0].speed)
        self.assertEqual((rows[0].metric, rows[0].failed), ("-", 1))


class TorrentVerdictTest(unittest.TestCase):
    def verdicts(self, records):
        return {r.variant: r.torrent for r in results.summarize(records)}

    def test_stock_is_the_reference_and_matching_variants_are_identical(self):
        got = self.verdicts([run("stock", 1, A, True), run("proto", 1, A), run("stream", 1)])
        self.assertEqual(got, {"stock": "reference", "proto": "same as stock", "stream": "-"})

    def test_different_infohash_is_flagged(self):
        self.assertEqual(self.verdicts([run("stock", 1, A, True), run("proto", 1, B)])["proto"], "DIFFERS")

    def test_one_differing_run_among_many_is_flagged(self):
        got = self.verdicts([run("stock", 1, A, True), run("proto", 1, A), run("proto", 1, B)])
        self.assertEqual(got["proto"], "DIFFERS")

    def test_stock_variants_that_disagree_are_flagged(self):
        got = self.verdicts([run("stock 1", 1, A, True), run("stock 4", 1, B, True)])
        self.assertEqual(set(got.values()), {"DIFFERS"})

    def test_without_stock_run_or_pin_the_torrent_is_not_verified(self):
        self.assertEqual(self.verdicts([run("proto", 1, A)])["proto"], "NOT VERIFIED")

    def test_pinned_stock_infohash_verifies_a_run_without_stock_rows(self):
        rows = results.summarize([run("proto", 1, A)], pinned={"model": A})
        self.assertEqual(rows[0].torrent, "same as stock")

    def test_pinned_stock_infohash_catches_a_wrong_torrent_without_stock_rows(self):
        rows = results.summarize([run("proto", 1, B)], pinned={"model": A})
        self.assertEqual(rows[0].torrent, "DIFFERS")

    def test_stock_run_that_differs_from_its_pin_is_flagged(self):
        rows = results.summarize([run("stock", 1, B, True), run("proto", 1, B)], pinned={"model": A})
        self.assertEqual([r.torrent for r in rows], ["DIFFERS", "DIFFERS"])

    def test_pin_of_another_job_does_not_verify(self):
        rows = results.summarize([run("proto", 1, A, job="hf")], pinned={"model": A})
        self.assertEqual(rows[0].torrent, "NOT VERIFIED")

    def test_reference_is_per_job(self):
        got = results.summarize([
            run("stock", 1, A, True, job="model"), run("proto", 1, A, job="model"),
            run("stock", 1, B, True, job="small"), run("proto", 1, B, job="small"),
        ])
        self.assertEqual([r.torrent for r in got], ["reference", "same as stock", "reference", "same as stock"])


class ProblemsTest(unittest.TestCase):
    def test_clean_rows_have_no_problems(self):
        self.assertEqual(results.problems(results.summarize([run("stock", 1, A, True), run("proto", 1, A)])), [])

    def test_unverified_torrent_is_a_problem(self):
        self.assertEqual(
            results.problems(results.summarize([run("proto", 1, A)])),
            ["model / proto: torrent not verified, no stock run and no pinned stock infohash for this job"],
        )

    def test_partial_failure_is_a_problem_once_per_variant(self):
        rows = results.summarize([
            run("micro", 1, metric="sha1", job="-"), run("micro", 2, metric="sha256", job="-"),
            run("micro", None, status="failed", job="-"),
        ])
        self.assertEqual(results.problems(rows), ["- / micro: 1 failed run"])

    def test_failures_and_differences_are_named(self):
        rows = results.summarize([run("stock", 1, A, True), run("proto", 1, B), run("x", None, status="failed")])
        self.assertEqual(
            results.problems(rows),
            ["model / proto: torrent differs from stock", "model / x: 1 failed run"],
        )


class RenderTest(unittest.TestCase):
    def test_every_row_carries_cpu_model_and_sha_ni(self):
        rows = results.summarize([run("stock", 88.4, A, True, cpu=47.21), run("stock", 95.2, A, True, cpu=45.0)])
        text = results.render(rows, cpu_model="i9-9900K", sha_ni="no")
        lines = text.splitlines()
        self.assertEqual(
            [c.strip() for c in lines[0].strip("|").split("|")],
            ["Job", "Variant", "Metric", "Runs", "Median MB/s", "Min", "Max", "Spread", "CPU s", "Torrent", "CPU", "SHA-NI"],
        )
        self.assertEqual(
            [c.strip() for c in lines[2].strip("|").split("|")],
            ["model", "stock", "build", "2", "92", "88", "95", "7%", "46.1", "reference", "i9-9900K", "no"],
        )

    def test_slow_results_keep_one_decimal(self):
        text = results.render(results.summarize([run("s", 1.26), run("s", 0.94)]), cpu_model="c", sha_ni="no")
        self.assertEqual([c.strip() for c in text.splitlines()[2].strip("|").split("|")][4:7], ["1.1", "0.9", "1.3"])

    def test_failed_only_row_shows_failure(self):
        text = results.render(results.summarize([run("s", None, status="failed")]), cpu_model="c", sha_ni="no")
        self.assertIn("| 0 of 1 |", text)

    def test_partly_failed_row_shows_measured_of_attempted(self):
        rows = results.summarize([run("s", 500), run("s", None, status="failed"), run("s", 100)])
        cells = [c.strip() for c in results.render(rows, cpu_model="c", sha_ni="no").splitlines()[2].strip("|").split("|")]
        self.assertEqual(cells[3:5], ["2 of 3", "300"])

    def test_summary_records_are_json_ready(self):
        rows = results.summarize([run("stock", 88.04, A, True, cpu=1.004), run("stock", 94.96, A, True, cpu=1.004)])
        record = results.summary_record(rows[0], {"cpu_model": "c", "sha_ni": False})
        self.assertEqual(
            record,
            {
                "type": "summary", "job": "model", "variant": "stock", "metric": "build", "runs": 2, "failed": 0,
                "median_mb_per_s": 91.5, "min_mb_per_s": 88.0, "max_mb_per_s": 95.0, "median_cpu_s": 1.0,
                "torrent": "reference", "infohashes": [A], "cpu_model": "c", "sha_ni": False,
            },
        )


if __name__ == "__main__":
    unittest.main()
