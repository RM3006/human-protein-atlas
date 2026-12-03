"""Shared HTTP streaming helpers for bulk bio-database downloads."""

import io
from collections.abc import Iterator


class IterBytesIO(io.RawIOBase):
    """Wrap an ``httpx`` byte-chunk iterator as a ``RawIOBase`` stream.

    Allows ``gzip.open`` or ``tarfile.open(..., mode="r|gz")`` to decompress
    large remote archives on the fly without buffering the compressed file.
    """

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks
        self._buf = b""

    def readable(self) -> bool:
        return True

    def readinto(self, b: bytearray) -> int:  # pyright: ignore[reportIncompatibleMethodOverride]
        # 1. Refill the internal buffer from the HTTP chunk iterator as needed.
        while not self._buf:
            try:
                self._buf = next(self._chunks)
            except StopIteration:
                return 0
        # 2. Copy up to len(b) bytes into the caller's target buffer.
        n = min(len(b), len(self._buf))
        b[:n] = self._buf[:n]
        self._buf = self._buf[n:]
        return n
