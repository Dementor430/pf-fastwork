import json
import re
import urllib.parse
import urllib.request

ENDPOINT = "https://huggingface.co"
REPO_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
TIMEOUT = 30


def model_info_url(repo, revision):
    if not REPO_ID.fullmatch(repo):
        raise ValueError(f"{repo!r} is not a Hugging Face repo id of the form org/name")
    return f"{ENDPOINT}/api/models/{repo}/revision/{urllib.parse.quote(revision, safe='')}?blobs=true"


def _hidden(path):
    return any(part.startswith(".") for part in path.split("/"))


def _file(sibling):
    path = sibling["rfilename"]
    if not isinstance(sibling.get("size"), int):
        raise ValueError(f"Hugging Face reported no size for {path}")
    lfs = sibling.get("lfs")
    return {"path": path, "size": sibling["size"]} | ({"sha256": lfs["sha256"]} if lfs else {})


def job_from_model_info(repo, info):
    files = [_file(s) for s in info.get("siblings") or [] if not _hidden(s["rfilename"])]
    if not files:
        raise ValueError(f"{repo} has no files to hash")
    return {"repoId": repo, "revision": info["sha"], "leaseId": "bench", "files": files}


def require_at_most(job, max_gib):
    total = sum(f["size"] for f in job["files"])
    if total > max_gib << 30:
        raise ValueError(
            f"{job['repoId']} is {total / (1 << 30):.1f} GiB and every run downloads all of it; "
            f"raise --hf-max-gib above {max_gib} to allow that"
        )


def fetch_job(repo, revision):
    request = urllib.request.Request(model_info_url(repo, revision), headers={"User-Agent": "bench-harness"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return job_from_model_info(repo, json.load(response))
