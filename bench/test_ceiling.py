import shutil
import tempfile
import unittest
from pathlib import Path

import ceiling
import jobs
import server


class SpansTest(unittest.TestCase):
    def test_spans_cover_every_file_in_order_without_overlap(self):
        files = [{"path": "a", "size": 10}, {"path": "empty", "size": 0}, {"path": "b", "size": 4}]
        self.assertEqual(
            ceiling.spans(files, span=4),
            [("a", 0, 3), ("a", 4, 7), ("a", 8, 9), ("b", 0, 3)],
        )

    def test_url_quotes_revision_and_path_like_pirateface(self):
        job = {"repoId": "org/m", "revision": "refs/pr/1", "files": []}
        self.assertEqual(ceiling.url("http://127.0.0.1:1", job, "sub dir/a b.bin"), "http://127.0.0.1:1/org/m/resolve/refs/pr/1/sub%20dir/a%20b.bin")


@unittest.skipUnless(shutil.which("nginx"), "nginx is not installed")
class FetchTest(unittest.TestCase):
    def test_fetches_every_byte_of_the_job(self):
        job = jobs.Job("tiny", "org/tiny", "rev0", (("a.bin", 300000), ("sub/b.bin", 0), ("c.bin", 70001)))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            jobs.materialize(job, root)
            with server.Nginx(root / "nginx", root / "web", server.free_port()) as nginx:
                self.assertEqual(ceiling.fetch(nginx.endpoint, job.payload(), span=65536), 370001)

    def test_short_answer_is_an_error(self):
        job = jobs.Job("tiny", "org/tiny", "rev0", (("a.bin", 1000),))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            jobs.materialize(job, root)
            longer = job.payload() | {"files": [{"path": "a.bin", "size": 5000}]}
            with server.Nginx(root / "nginx", root / "web", server.free_port()) as nginx:
                with self.assertRaises(ceiling.ShortRead):
                    ceiling.fetch(nginx.endpoint, longer, span=2000)


if __name__ == "__main__":
    unittest.main()
