"""Read verified developer inputs on Python 3.12, including frames without a size."""
from zstandard import ZstdDecompressor


def decompress(data):
    with ZstdDecompressor().stream_reader(data) as stream:
        return stream.read()
