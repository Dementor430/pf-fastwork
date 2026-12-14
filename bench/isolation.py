import os
import urllib.parse
from pathlib import Path

DEAD_API = "http://127.0.0.1:9"
LOOPBACK = "127.0.0.1"
ENDPOINT_HOSTS = {LOOPBACK, "huggingface.co"}
KEPT = (
    "PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR",
    "XDG_CACHE_HOME", "XDG_DATA_HOME", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NIX_SSL_CERT_FILE",
)
SANDBOXED = ("XDG_CONFIG_HOME", "PF_CACHE", "PIRATEFACE_SEEDS")


def worker_env(base, run_dir, endpoint):
    env = {key: base[key] for key in KEPT if key in base}
    return env | {
        "PF_API": DEAD_API,
        "HF_ENDPOINT": endpoint,
        "HF_TOKEN": "",
        "BENCH_SANDBOX": str(run_dir),
        "XDG_CONFIG_HOME": f"{run_dir}/config",
        "PF_CACHE": f"{run_dir}/cache",
        "PIRATEFACE_SEEDS": f"{run_dir}/seeds",
    }


def _host(url):
    return urllib.parse.urlsplit(url).hostname


def _inside(path, folder):
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(folder))


def _sandbox_violations(env):
    sandbox = env.get("BENCH_SANDBOX")
    if not sandbox:
        return ["BENCH_SANDBOX must name the bench directory that holds all state"]
    found = [
        f"{name} must point into the bench directory {sandbox}"
        for name in SANDBOXED
        if not env.get(name) or not _inside(env[name], sandbox)
    ]
    if env.get("XDG_CONFIG_HOME") and (Path(env["XDG_CONFIG_HOME"]) / "pirateface" / "key").exists():
        found.append("XDG_CONFIG_HOME holds a pirateface account key; the benchmark uses no account")
    return found


def violations(env):
    found = []
    if _host(env.get("PF_API", "")) != LOOPBACK:
        found.append("PF_API must point at 127.0.0.1 so nothing can reach the real site")
    if _host(env.get("HF_ENDPOINT", "")) not in ENDPOINT_HOSTS:
        found.append("HF_ENDPOINT must be the local harness or huggingface.co")
    if env.get("HF_TOKEN"):
        found.append("HF_TOKEN must be empty; the benchmark is anonymous")
    if env.get("PIRATEFACE_KEY"):
        found.append("PIRATEFACE_KEY must not be set; the benchmark uses no account")
    return found + _sandbox_violations(env)
