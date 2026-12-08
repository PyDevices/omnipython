# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

import asyncio
import contextlib
import io
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

from audiodev import AudioFormat, PCMOutput  # noqa: E402


class SDLBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
        global sdl2_audio
        from audiodev import sdl2_audio as _sdl2_audio

        sdl2_audio = _sdl2_audio

    def test_sync_output_controls_and_drain(self):
        output = sdl2_audio.pcm_out(AudioFormat(8000, 1, 16), queue_ms=10)
        self.assertIsInstance(output, PCMOutput)
        self.assertIsInstance(output, sdl2_audio.SDLPCMOutput)
        self.assertTrue(callable(output.service))
        self.assertTrue(callable(output.queued_size))
        output.set_volume(50)
        output.write((1000).to_bytes(2, "little", signed=True) * 16)
        output.mute()
        output.write(b"\xff\x7f" * 16)
        output.mute(False)
        output.service()
        output.drain()
        output.close()
        self.assertFalse(output.is_open)

    def test_async_output_and_cancellation(self):
        async def run():
            output = sdl2_audio.pcm_out(AudioFormat(8000, 1, 16), queue_ms=10)
            await output.awrite(b"\0\0" * 80)
            await output.adrain()

            async def fill_forever():
                while True:
                    await output.awrite(b"\0\0" * 80)

            task = asyncio.create_task(fill_forever())
            await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            output.close()

        asyncio.run(run())

    # A device can stop existing under an open output: an SDL_Quit or
    # SDL_QuitSubSystem elsewhere in the program closes it, and SDL then
    # refuses its ID ("Invalid audio device ID"). That used to raise from
    # every write, which is the app's audio timer, until the output closed.

    def _lost_output(self):
        output = sdl2_audio.pcm_out(AudioFormat(8000, 1, 16), queue_ms=10, coalesce_ms=5)
        output.write(b"\0\0" * 400)
        self.assertTrue(output.device)
        sdl2_audio.sdl.SDL_CloseAudioDevice(output.device)
        return output

    def test_device_closed_elsewhere_is_reopened_not_raised(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            output = self._lost_output()
            for _ in range(5):
                self.assertEqual(output.write(b"\0\0" * 400), 800)
                output.service()
        self.assertEqual(output.losses, 1)
        self.assertEqual(output.device, 0)
        self.assertGreater(output.lost_bytes, 0)
        self.assertEqual(said.getvalue().count("went away"), 1)
        with contextlib.redirect_stdout(said), mock.patch.object(sdl2_audio, "LOST_RETRY_MS", 0):
            output._retry_at = sdl2_audio._deadline_ms(0)
            output.service()
            self.assertTrue(output.device)
            output.write(b"\0\0" * 400)
        self.assertGreater(output.queued_size(), 0)
        self.assertEqual(said.getvalue().count("is back"), 1)
        self.assertEqual(output.losses, 1)
        output.close()

    def test_device_that_cannot_reopen_stays_quiet(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            output = self._lost_output()
            with mock.patch.object(sdl2_audio, "LOST_RETRY_MS", 0), \
                    mock.patch.object(sdl2_audio.sdl, "SDL_OpenAudioDevice", return_value=0):
                for _ in range(20):
                    output.write(b"\0\0" * 400)
                    output.service()
                self.assertEqual(output.device, 0)
                self.assertEqual(output.queued_size(), 0)
                self.assertFalse(output.is_active())
                self.assertFalse(output.drain(timeout_ms=50))
        self.assertEqual(output.losses, 1)
        self.assertEqual(said.getvalue().count("went away"), 1)
        self.assertNotIn("is back", said.getvalue())
        output.close()


if __name__ == "__main__":
    unittest.main()
