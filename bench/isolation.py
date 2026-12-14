import urllib.parse

DEAD_API = "http://127.0.0.1:9"
LOOPBACK = "127.0.0.1"
ENDPOINT_HOSTS = {LOOPBACK, "huggingface.co"}
DROPPED = {"PIRATEFACE_KEY", "PF_NO_BLOCK_PROOFS", "PF_DISABLE"}


def worker_env(base, run_dir, endpoint):
    env = {key: value for key, value in base.items() if key not in DROPPED}
    return env | {
        "PF_API": DEAD_API,
        "HF_ENDPOINT": endpoint,
        "HF_TOKEN": "",
        "XDG_CONFIG_HOME": f"{run_dir}/config",
        "PF_CACHE": f"{run_dir}/cache",
        "PIRATEFACE_SEEDS": f"{run_dir}/seeds",
    }


def _host(url):
    return urllib.parse.urlsplit(url).hostname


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
    if not env.get("XDG_CONFIG_HOME"):
        found.append("XDG_CONFIG_HOME must point into the bench directory")
    return found
