# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check byte offsets and frame counts with short reads and writes."""

from array import array
from io import BytesIO
import sys

import audiocore
import audioutility
from audiodev import AudioFormat, PCMOutput, pump
from audiodev.emulated_audio import wav_header
from audiodev.sample_out import AudioOut


class TypedReader:
    """Stand in for a build where audiocore returns views of samples."""

    def get_structure(self, sample):
        return audiocore.get_structure(sample)

    def reset_buffer(self, sample):
        self.index = 0

    def get_buffer(self, sample):
        self.index += 1
        return int(self.index < len(self.blocks)), self.blocks[self.index - 1]


class ShortOutput(PCMOutput):
    def __init__(self, fmt):
        super().__init__(fmt)
        self.data = bytearray()
        self.limits = [5, 0, 7]

    def write(self, buf):
        count = min(self.limits.pop(0), len(buf)) if self.limits else len(buf)
        self.data.extend(bytes(buf[:count]))
        return count


def signed_pcm(values, code):
    """Calculate the expected signed samples independently of the byte reader."""
    result = array("h")
    for value in values:
        if code == "B":
            value = (value - 128) << 8
        elif code == "b":
            value <<= 8
        elif code == "H":
            value -= 32768
        result.append(value)
    return bytes(result)


def check_ring(sample, pcm):
    # Eight frames of room force a retry inside the long middle read.
    feed = pump.Prefetch(sample, frames=4, capacity=2)
    block = 4 * sample.channel_count * 2
    data = bytearray()
    try:
        assert feed.ring.sample_rate == sample.sample_rate
        assert feed.ring.channel_count == sample.channel_count
        for _ in range(32):
            feed.service()
            if feed.ring.level() >= block:
                data.extend(bytes(audiocore.get_buffer(feed.ring)[1]))
            if feed.finished():
                break
        assert feed.finished(), ("stuck", feed.wrote, feed.ring.level())
        assert feed.wrote == len(pcm), (feed.wrote, len(pcm))
        assert data == pcm + bytes(-len(pcm) % block), ("ring", len(data))
        assert feed.ring.stats()[3] == 0
    finally:
        feed.deinit()


def check_output(sample, pcm, signed, prefetch=False):
    bits = 16 if prefetch else sample.bits_per_sample
    fmt = AudioFormat(sample.sample_rate, sample.channel_count, bits, signed)
    sink = ShortOutput(fmt)
    out = AudioOut(sink, pump=prefetch)
    try:
        out.play(sample)
        for _ in range(16):
            assert out._played_frames == len(sink.data) // fmt.frame_size, (
                out._played_frames, len(sink.data), fmt.frame_size)
            if not out.playing:
                break
            out.service()
        assert not out.playing and sink.data == pcm, ("output", len(sink.data))
    finally:
        out.close()


def check_wave(channels):
    # A file-backed source passes through Prefetch before the transport.
    fmt = AudioFormat(8000, channels, 8, signed=False)
    pcm = bytes(range(256)) + b"\x00\x7f\x80\xff"
    sample = audiocore.WaveFile(BytesIO(wav_header(fmt, len(pcm)) + pcm))
    try:
        check_output(sample, signed_pcm(pcm, "B"), True, prefetch=True)
    finally:
        sample.deinit()


def check(code, channels):
    width = 1 if code in "bB" else 2
    pcm = bytes((i * 37 + 128) % 256 for i in range(27 * channels * width))
    values = array(code, pcm)
    expected = signed_pcm(values, code)
    sample = audiocore.RawSample(values, sample_rate=8000, channel_count=channels)
    try:
        if hasattr(audioutility, "GET_BUFFER_DONE"):
            # The new reader must work even without the debug helpers.
            sys.modules["audiocore"] = object()
        check_ring(sample, expected)
        reader = TypedReader()
        sys.modules["audiocore"] = reader
        sys.modules["audioutility"] = object()
        view = memoryview(values)
        reader.blocks = (view[:3 * channels], view[:0], view[3 * channels:25 * channels],
                         view[25 * channels:], view[:0])
        check_ring(sample, expected)
        # An empty MORE_DATA stops direct playback after the first three frames.
        check_output(sample, pcm[:3 * channels * width], code in "bh")
        assert reader.index == 2
        reader.blocks = (view[:3 * channels], view[3 * channels:25 * channels],
                         view[25 * channels:], view[:0])
        check_output(sample, pcm, code in "bh")
        # A short write on the terminal read must defer the end of playback.
        reader.blocks = (view,)
        check_output(sample, pcm, code in "bh")
    finally:
        sys.modules["audiocore"] = audiocore
        sys.modules["audioutility"] = audioutility
        sample.deinit()


if __name__ == "__main__":
    pump.module()  # Load the real ring before replacing the sample reader.
    for channels in (1, 2):
        check_wave(channels)
        print("OK WAV", channels)
    for code in "bBhH":
        for channels in (1, 2):
            check(code, channels)
            print("OK", code, channels)
