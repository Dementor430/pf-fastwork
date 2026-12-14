import dataclasses
import os
import platform
from pathlib import Path

SHA_FLAGS = {"sha_ni", "sha2"}
GIB = 1 << 30


@dataclasses.dataclass(frozen=True)
class Cpu:
    model: str
    logical_cpus: int
    sha_ni: bool | None
    avx2: bool | None
    avx512: bool | None
    hypervisor: bool | None

    @property
    def sha_ni_label(self):
        return label(self.sha_ni)


def label(known):
    return "unknown" if known is None else "yes" if known else "no"


def parse_cpuinfo(text):
    fields = [line.split(":", 1) for line in text.splitlines() if ":" in line]
    fields = [(key.strip(), value.strip()) for key, value in fields]
    models = [value for key, value in fields if key == "model name"]
    listed = [value.split() for key, value in fields if key in ("flags", "Features")]
    flags = {flag for values in listed for flag in values}

    def has(*names):
        return bool(flags & set(names)) if listed else None

    return Cpu(
        model=models[0] if models else "unknown",
        logical_cpus=sum(key == "processor" for key, _ in fields),
        sha_ni=has(*SHA_FLAGS),
        avx2=has("avx2"),
        avx512=has("avx512f"),
        hypervisor=has("hypervisor"),
    )


def virtualization(cpu, kernel_release):
    if "microsoft" in kernel_release.lower():
        return "WSL2" if "wsl2" in kernel_release.lower() else "WSL"
    if cpu.hypervisor is None:
        return "unknown"
    return "hypervisor" if cpu.hypervisor else "none detected"


def parse_meminfo(text):
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return None


def page_cache_warnings(job_bytes, available):
    if available is None:
        return []
    return [
        f"job {name} is {size / GIB:.1f} GiB but only {available / GIB:.1f} GiB of RAM is available, "
        "so nginx reads part of it from disk; compare with the source ceiling row"
        for name, size in job_bytes.items()
        if size > available
    ]


def _read(path):
    return Path(path).read_text() if Path(path).exists() else ""


def detect():
    return parse_cpuinfo(_read("/proc/cpuinfo"))


def available_memory():
    return parse_meminfo(_read("/proc/meminfo"))


def describe():
    cpu = detect()
    return {
        "cpu_model": cpu.model,
        "sha_ni": cpu.sha_ni,
        "avx2": cpu.avx2,
        "avx512": cpu.avx512,
        "logical_cpus": cpu.logical_cpus or os.cpu_count(),
        "kernel": platform.release(),
        "virtualization": virtualization(cpu, platform.release()),
    }
