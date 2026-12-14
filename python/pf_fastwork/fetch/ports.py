import dataclasses
from collections.abc import Iterator
from typing import Protocol, Self, runtime_checkable

DEFAULT_SPAN = 32 << 20
DEFAULT_HELD_SPANS = 2


@dataclasses.dataclass(frozen=True)
class FileRequest:
    repo: str
    revision: str
    path: str
    expected_size: int | None = None
    offset: int = 0


@runtime_checkable
class Span(Protocol):
    offset: int
    data: memoryview

    def release(self) -> None: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc) -> None: ...


@runtime_checkable
class SpanSource(Protocol):
    path: str
    length: int | None
    size: int

    def __iter__(self) -> Iterator[Span]: ...

    def close(self) -> None: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc) -> None: ...


@runtime_checkable
class Fetcher(Protocol):
    def open(self, file: FileRequest) -> SpanSource: ...

    def close(self) -> None: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc) -> None: ...
