import tempfile
import unittest
from pathlib import Path

import jobs

MIB = 1 << 20
GIB = 1 << 30


class CatalogTest(unittest.TestCase):
    def test_model_job_is_the_two_file_four_gib_baseline(self):
        self.assertEqual(jobs.MODEL.repo, "org/model")
        self.assertEqual(jobs.MODEL.files, (("a.bin", 3 * GIB), ("b.bin", GIB)))

    def test_many_small_job_has_hundreds_of_files_under_one_mib(self):
        sizes = [size for _, size in jobs.MANY_SMALL.files]
        self.assertGreaterEqual(len(sizes), 300)
        self.assertLess(max(sizes), MIB)

    def test_many_small_job_covers_block_and_piece_edges(self):
        sizes = {size for _, size in jobs.MANY_SMALL.files}
        self.assertLessEqual({0, 1, 16383, 16384, 16385, 262144, MIB - 1}, sizes)

    def test_many_small_job_is_the_same_every_time(self):
        self.assertEqual(jobs.many_small().files, jobs.many_small().files)

    def test_many_small_paths_are_unique_and_nested(self):
        paths = [path for path, _ in jobs.MANY_SMALL.files]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue(any("/" in path for path in paths))

    def test_huge_job_is_one_file_of_the_requested_size(self):
        self.assertEqual(jobs.huge(20).files, (("huge.bin", 20 * GIB),))

    def test_payload_has_the_shape_pirateface_leases_use(self):
        job = jobs.Job("tiny", "org/tiny", "rev0", (("a", 3), ("d/b", 0)))
        self.assertEqual(
            job.payload(),
            {
                "repoId": "org/tiny",
                "revision": "rev0",
                "leaseId": "bench",
                "files": [{"path": "a", "size": 3}, {"path": "d/b", "size": 0}],
            },
        )

    def test_seeded_jobs_pin_the_stock_infohash(self):
        self.assertEqual(jobs.MODEL.stock_infohash, "dac9309c849ff54d06af717bb9754e63c51d63d1")
        self.assertEqual(jobs.MANY_SMALL.stock_infohash, "55a47152ab927fca434cce2805dd237b4a749744")
        self.assertEqual(jobs.huge(20).stock_infohash, "bae260c7d40e90317d5a4b8b48d9bd498f90d2a8")

    def test_huge_job_of_an_unmeasured_size_has_no_pin(self):
        self.assertIsNone(jobs.huge(24).stock_infohash)

    def test_total_bytes(self):
        self.assertEqual(jobs.MODEL.total_bytes, 4 * GIB)


class ContentTest(unittest.TestCase):
    def test_content_has_exact_size_across_chunk_boundaries(self):
        chunks = list(jobs.content("org/tiny", "a", 2 * jobs.CHUNK + 5))
        self.assertEqual([len(c) for c in chunks], [jobs.CHUNK, jobs.CHUNK, 5])

    def test_content_is_reproducible(self):
        self.assertEqual(b"".join(jobs.content("org/tiny", "a", 1000)), b"".join(jobs.content("org/tiny", "a", 1000)))

    def test_content_differs_between_files(self):
        self.assertNotEqual(b"".join(jobs.content("org/tiny", "a", 64)), b"".join(jobs.content("org/tiny", "b", 64)))

    def test_empty_file_has_no_chunks(self):
        self.assertEqual(list(jobs.content("org/tiny", "a", 0)), [])


class MaterializeTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        self.job = jobs.Job("tiny", "org/tiny", "rev0", (("a.bin", 1000), ("sub/b.bin", 0), ("c.bin", 70000)))

    def tearDown(self):
        self._dir.cleanup()

    def served(self, path):
        return self.root / "web" / "org/tiny/resolve/rev0" / path

    def test_writes_every_file_where_nginx_serves_the_resolve_url(self):
        jobs.materialize(self.job, self.root)
        self.assertEqual(self.served("a.bin").read_bytes(), b"".join(jobs.content("org/tiny", "a.bin", 1000)))
        self.assertEqual(self.served("sub/b.bin").stat().st_size, 0)
        self.assertEqual(self.served("c.bin").stat().st_size, 70000)

    def test_missing_bytes_counts_only_files_not_yet_generated(self):
        self.assertEqual(jobs.missing_bytes(self.job, self.root), 71000)
        jobs.materialize(self.job, self.root)
        self.assertEqual(jobs.missing_bytes(self.job, self.root), 0)
        self.served("c.bin").unlink()
        self.assertEqual(jobs.missing_bytes(self.job, self.root), 70000)

    def test_existing_generated_file_is_not_rewritten(self):
        jobs.materialize(self.job, self.root)
        before = self.served("a.bin").stat().st_mtime_ns
        jobs.materialize(self.job, self.root)
        self.assertEqual(self.served("a.bin").stat().st_mtime_ns, before)

    def test_foreign_file_of_the_right_size_is_replaced(self):
        self.served("a.bin").parent.mkdir(parents=True)
        self.served("a.bin").write_bytes(bytes(1000))
        self.assertEqual(jobs.missing_bytes(self.job, self.root), 71000)
        jobs.materialize(self.job, self.root)
        self.assertEqual(self.served("a.bin").read_bytes(), b"".join(jobs.content("org/tiny", "a.bin", 1000)))

    def test_truncated_file_is_regenerated(self):
        jobs.materialize(self.job, self.root)
        self.served("c.bin").write_bytes(b"short")
        jobs.materialize(self.job, self.root)
        self.assertEqual(self.served("c.bin").stat().st_size, 70000)


class DiskCheckTest(unittest.TestCase):
    def test_enough_space_passes(self):
        jobs.require_free_space(needed=10 * GIB, free=12 * GIB, where="/x")

    def test_too_little_space_names_the_shortfall(self):
        with self.assertRaisesRegex(jobs.NotEnoughDisk, "needs 21.0 GiB .* 5.0 GiB free"):
            jobs.require_free_space(needed=20 * GIB, free=5 * GIB, where="/x")

    def test_margin_is_kept_free(self):
        with self.assertRaises(jobs.NotEnoughDisk):
            jobs.require_free_space(needed=10 * GIB, free=10 * GIB + 5, where="/x")

    def test_nothing_to_write_needs_no_space(self):
        jobs.require_free_space(needed=0, free=0, where="/x")


if __name__ == "__main__":
    unittest.main()
