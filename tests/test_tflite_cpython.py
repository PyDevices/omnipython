# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""utils/tflite.py runs a model with the firmware's ``tflite`` API over LiteRT.

LiteRT's interpreter is stood in for here, so what's checked is the API the
firmware module has: inputs filled by a callable or quantized from an array,
outputs in the model's dtype, the post-processing callback, and the message
when no interpreter is installed. A real model's run is in the Wake word
check, with LiteRT installed.
"""

import importlib
from pathlib import Path
import sys
import tempfile
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

try:
    import numpy as np
except ImportError:
    np = None


class _Interpreter:
    """A model with one int8 input of 1 x 3 and one uint8 output of 1 x 1:
    the output is the sum of the input's raw values plus 128."""

    def __init__(self, model_content=None, model_path=None):
        self.content = model_content
        self.tensors = {}
        self.invokes = 0

    def allocate_tensors(self):
        pass

    def get_input_details(self):
        return [{"index": 0, "shape": np.array([1, 3]), "dtype": np.int8, "quantization": (0.5, -10)}]

    def get_output_details(self):
        return [{"index": 7, "shape": np.array([1, 1]), "dtype": np.uint8, "quantization": (0.00390625, 0)}]

    def set_tensor(self, index, value):
        assert value.dtype == np.int8 and value.shape == (1, 3)
        self.tensors[index] = value.copy()

    def invoke(self):
        self.invokes += 1
        self.tensors[7] = np.array([[int(self.tensors[0].astype(int).sum()) + 128]], dtype=np.uint8)

    def get_tensor(self, index):
        return self.tensors[index]


@unittest.skipIf(np is None, "numpy isn't installed")
class TestTflite(unittest.TestCase):
    def setUp(self):
        litert = types.ModuleType("ai_edge_litert")
        litert.interpreter = types.ModuleType("ai_edge_litert.interpreter")
        litert.interpreter.Interpreter = _Interpreter
        saved = {k: sys.modules.get(k) for k in ("ai_edge_litert", "ai_edge_litert.interpreter", "tflite")}
        sys.modules.update({"ai_edge_litert": litert, "ai_edge_litert.interpreter": litert.interpreter})
        sys.modules.pop("tflite", None)

        def restore():
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

        self.addCleanup(restore)
        self.tflite = importlib.import_module("tflite")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "model.tflite"
        path.write_bytes(b"\x00" * 64)
        self.model = self.tflite.Model(str(path))

    def test_the_model_describes_its_tensors_as_the_firmware_does(self):
        m = self.model
        self.assertEqual((m.len, m.input_shape, m.output_shape), (64, ((1, 3),), ((1, 1),)))
        self.assertEqual((m.input_dtype, m.output_dtype), (("b",), ("B",)))
        self.assertEqual((m.input_scale, m.input_zero_point), ((0.5,), (-10,)))

    def test_a_callable_fills_the_raw_tensor(self):
        seen = []

        def fill(buf, shape, dtype):
            seen.append((len(buf), shape, dtype))
            buf[:] = bytes([1, 2, 0xFF])  # 1, 2, -1 as int8

        out = self.model.predict([fill])
        self.assertEqual(seen, [(3, (1, 3), ord("b"))])
        self.assertEqual(out[0].dtype, np.uint8)
        self.assertEqual(int(out[0][0][0]), 130)

    def test_an_array_is_quantized_and_truncated(self):
        out = self.model.predict([np.array([1.0, 2.0, 3.2])])
        # 1/0.5-10 = -8, 2/0.5-10 = -6, 3.2/0.5-10 = -3.6 -> -3: -17 + 128
        self.assertEqual(int(out[0][0][0]), 111)

    def test_postprocess_and_a_one_shot_callback(self):
        self.model.postprocess = lambda model, inputs, outputs: "post"
        self.assertEqual(self.model.predict([np.zeros(3)]), "post")
        self.assertEqual(self.model.predict([np.zeros(3)], callback=lambda m, i, o: "once"), "once")

    def test_the_wrong_inputs_say_so(self):
        with self.assertRaises(ValueError):
            self.model.predict(np.zeros(3))
        with self.assertRaises(ValueError):
            self.model.predict([np.zeros(3), np.zeros(3)])
        with self.assertRaises(ValueError):
            self.model.predict([np.zeros(4)])


@unittest.skipIf(np is None, "numpy isn't installed")
class TestWithoutLiteRT(unittest.TestCase):
    def test_import_says_what_to_install(self):
        blocked = {k: None for k in ("ai_edge_litert", "ai_edge_litert.interpreter", "tflite_runtime",
                                    "tflite_runtime.interpreter", "tensorflow")}
        saved = {k: sys.modules.get(k) for k in list(blocked) + ["tflite"]}
        sys.modules.update(blocked)
        sys.modules.pop("tflite", None)
        try:
            with self.assertRaises(ImportError) as caught:
                importlib.import_module("tflite")
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        self.assertIn("pip install ai-edge-litert", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
