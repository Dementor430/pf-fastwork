import tempfile
import unittest
from pathlib import Path

import isolation

BASE = {"PATH": "/bin", "HF_TOKEN": "hf_secret", "PIRATEFACE_KEY": "k", "PF_API": "https://pirateface.co"}


class WorkerEnvTest(unittest.TestCase):
    def setUp(self):
        self.env = isolation.worker_env(BASE, "/b/run", "http://127.0.0.1:18080")

    def test_site_api_points_at_a_dead_loopback_port(self):
        self.assertEqual(self.env["PF_API"], "http://127.0.0.1:9")

    def test_credentials_are_removed(self):
        self.assertEqual(self.env["HF_TOKEN"], "")
        self.assertNotIn("PIRATEFACE_KEY", self.env)

    def test_state_goes_to_the_run_directory(self):
        self.assertEqual(self.env["XDG_CONFIG_HOME"], "/b/run/config")
        self.assertEqual(self.env["PF_CACHE"], "/b/run/cache")
        self.assertEqual(self.env["PIRATEFACE_SEEDS"], "/b/run/seeds")

    def test_block_proofs_cannot_be_switched_off_from_outside(self):
        env = isolation.worker_env(BASE | {"PF_NO_BLOCK_PROOFS": "1", "PF_DISABLE": "1"}, "/b/run", "http://127.0.0.1:1")
        self.assertNotIn("PF_NO_BLOCK_PROOFS", env)
        self.assertNotIn("PF_DISABLE", env)

    def test_endpoint_and_what_uv_needs_are_kept(self):
        self.assertEqual(self.env["HF_ENDPOINT"], "http://127.0.0.1:18080")
        self.assertEqual(self.env["PATH"], "/bin")
        self.assertEqual(self.env["BENCH_SANDBOX"], "/b/run")

    def test_nothing_else_from_the_callers_shell_reaches_the_worker(self):
        noisy = {
            "PATH": "/bin", "HOME": "/home/u", "BENCH_TQDM": "1", "BENCH_JOB": "/x", "http_proxy": "http://p", "HTTP_PROXY": "http://p",
            "HTTPS_PROXY": "http://p", "PF_QUIET": "1", "PF_API_BASE": "https://pirateface.co", "PYTHONPATH": "/evil",
            "UV_PYTHON": "3.9", "LD_PRELOAD": "/x.so", "SOMETHING_NEW": "1",
        }
        env = isolation.worker_env(noisy, "/b/run", "http://127.0.0.1:1")
        self.assertEqual(
            set(env),
            {"PATH", "HOME", "PF_API", "HF_ENDPOINT", "HF_TOKEN", "XDG_CONFIG_HOME", "PF_CACHE", "PIRATEFACE_SEEDS", "BENCH_SANDBOX"},
        )

    def test_built_environment_has_no_violations(self):
        self.assertEqual(isolation.violations(self.env), [])
        self.assertEqual(isolation.violations(isolation.worker_env(BASE, "/b/run", "https://huggingface.co")), [])


class ViolationsTest(unittest.TestCase):
    def good(self, **changes):
        return isolation.worker_env({}, "/b/run", "http://127.0.0.1:1") | changes

    def test_real_site_api_is_a_violation(self):
        self.assertEqual(len(isolation.violations(self.good(PF_API="https://pirateface.co"))), 1)

    def test_missing_site_api_is_a_violation_because_the_default_is_the_real_site(self):
        env = self.good()
        del env["PF_API"]
        self.assertEqual(len(isolation.violations(env)), 1)

    def test_token_is_a_violation(self):
        self.assertEqual(len(isolation.violations(self.good(HF_TOKEN="hf_x"))), 1)

    def test_account_key_is_a_violation(self):
        self.assertEqual(len(isolation.violations(self.good(PIRATEFACE_KEY="k"))), 1)

    def test_unknown_endpoint_host_is_a_violation(self):
        self.assertEqual(len(isolation.violations(self.good(HF_ENDPOINT="https://pirateface.co"))), 1)
        self.assertEqual(len(isolation.violations(self.good(HF_ENDPOINT="https://huggingface.co.evil.example"))), 1)

    def test_config_home_outside_the_sandbox_is_a_violation(self):
        self.assertEqual(len(isolation.violations(self.good(XDG_CONFIG_HOME="/home/u/.config"))), 1)
        self.assertEqual(len(isolation.violations(self.good(XDG_CONFIG_HOME="/b/run/../../home/u/.config"))), 1)

    def test_cache_and_seeds_outside_the_sandbox_are_violations(self):
        self.assertEqual(len(isolation.violations(self.good(PF_CACHE="/home/u/.cache/pirateface", PIRATEFACE_SEEDS="/home/u/seeds"))), 2)

    def test_missing_sandbox_is_a_violation(self):
        env = self.good()
        del env["BENCH_SANDBOX"]
        self.assertEqual(len(isolation.violations(env)), 1)

    def test_config_home_with_an_account_key_is_a_violation(self):
        with tempfile.TemporaryDirectory() as folder:
            env = isolation.worker_env({}, folder, "http://127.0.0.1:1")
            self.assertEqual(isolation.violations(env), [])
            key = Path(folder) / "config" / "pirateface" / "key"
            key.parent.mkdir(parents=True)
            key.write_text("secret")
            self.assertEqual(len(isolation.violations(env)), 1)

    def test_missing_config_home_is_a_violation(self):
        env = self.good()
        del env["XDG_CONFIG_HOME"]
        self.assertEqual(len(isolation.violations(env)), 1)


if __name__ == "__main__":
    unittest.main()
