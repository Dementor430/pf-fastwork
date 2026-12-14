import unittest

import hf

INFO = {
    "sha": "5f91d94bd9cd7190a9f3216ff93cd1dd95f2c7be",
    "siblings": [
        {"rfilename": ".gitattributes", "size": 391},
        {"rfilename": "config.json", "size": 662},
        {"rfilename": "onnx/.hidden/x", "size": 5},
        {"rfilename": "pytorch_model.bin", "size": 2514146, "lfs": {"sha256": "b7" * 32, "size": 2514146}},
    ],
}


class JobFromModelInfoTest(unittest.TestCase):
    def setUp(self):
        self.job = hf.job_from_model_info("sshleifer/tiny-gpt2", INFO)

    def test_revision_is_pinned_to_the_commit(self):
        self.assertEqual(self.job["revision"], INFO["sha"])
        self.assertEqual(self.job["repoId"], "sshleifer/tiny-gpt2")
        self.assertEqual(self.job["leaseId"], "bench")

    def test_hidden_files_are_left_out_like_pirateface_does(self):
        self.assertEqual([f["path"] for f in self.job["files"]], ["config.json", "pytorch_model.bin"])

    def test_lfs_files_carry_their_sha256_and_plain_files_do_not(self):
        self.assertEqual(self.job["files"][0], {"path": "config.json", "size": 662})
        self.assertEqual(self.job["files"][1], {"path": "pytorch_model.bin", "size": 2514146, "sha256": "b7" * 32})

    def test_file_without_size_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "config.json"):
            hf.job_from_model_info("a/b", {"sha": "x", "siblings": [{"rfilename": "config.json"}]})

    def test_repo_without_files_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "no files"):
            hf.job_from_model_info("a/b", {"sha": "x", "siblings": [{"rfilename": ".gitattributes", "size": 1}]})


class DownloadLimitTest(unittest.TestCase):
    def test_job_within_limit_passes(self):
        hf.require_at_most({"repoId": "a/b", "files": [{"path": "x", "size": 1 << 30}]}, max_gib=1)

    def test_job_over_limit_names_size_and_flag(self):
        with self.assertRaisesRegex(ValueError, "a/b is 3.0 GiB.*--hf-max-gib"):
            hf.require_at_most({"repoId": "a/b", "files": [{"path": "x", "size": 3 << 30}]}, max_gib=2)


class UrlTest(unittest.TestCase):
    def test_model_info_url_is_read_only_hugging_face_api(self):
        self.assertEqual(
            hf.model_info_url("org/name", "refs/pr/1"),
            "https://huggingface.co/api/models/org/name/revision/refs%2Fpr%2F1?blobs=true",
        )

    def test_repo_id_must_be_org_slash_name(self):
        for bad in ("name", "a/b/c", "a/b?x=1", "../b", "a/ b"):
            with self.subTest(bad), self.assertRaises(ValueError):
                hf.model_info_url(bad, "main")


if __name__ == "__main__":
    unittest.main()
