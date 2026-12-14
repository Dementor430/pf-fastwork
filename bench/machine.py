import dataclasses
import os
import platform
from pathlib import Path

SHA_FLAGS = {"sha_ni", "sha2"}


@dataclasses.dataclass(frozen=True)
class Cpu:
    model: str
    logical_cpus: int
    sha_ni: bool
    avx2: bool
    avx512: bool

    @property
    def sha_ni_label(self):
        return "yes" if self.sha_ni else "no"


def parse_cpuinfo(text):
    fields = [line.split(":", 1) for line in text.splitlines() if ":" in line]
    fields = [(key.strip(), value.strip()) for key, value in fields]
    models = [value for key, value in fields if key == "model name"]
    flags = {flag for key, value in fields if key in ("flags", "Features") for flag in value.split()}
    return Cpu(
        model=models[0] if models else "unknown",
        logical_cpus=sum(key == "processor" for key, _ in fields),
        sha_ni=bool(flags & SHA_FLAGS),
        avx2="avx2" in flags,
        avx512="avx512f" in flags,
    )


def detect():
    path = Path("/proc/cpuinfo")
    return parse_cpuinfo(path.read_text() if path.exists() else "")


def describe():
    cpu = detect()
    return {
        "cpu_model": cpu.model,
        "sha_ni": cpu.sha_ni,
        "avx2": cpu.avx2,
        "avx512": cpu.avx512,
        "logical_cpus": cpu.logical_cpus or os.cpu_count(),
        "kernel": platform.release(),
    }
