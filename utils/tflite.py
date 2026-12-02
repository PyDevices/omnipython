# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""tflite on CPython: run a ``.tflite`` model with the same API as the
firmware's ``tflite`` module (omnipython-builds' modules/tflite), over LiteRT.

    model = tflite.Model("hey_jarvis.tflite")
    out = model.predict([fill])[0]     # fill(buf, shape, dtype) writes the input

An app imports tflite and doesn't care which runtime it's on. Inputs are numpy
arrays, quantized to the tensor's type as the firmware does it, or callables
that fill the tensor's raw bytes; outputs are numpy arrays in the model's own
dtype, still quantized. Streaming models such as ESPHome's microWakeWord models
keep their state between calls, as on a board.

It needs a LiteRT interpreter, which isn't installed with omnipython-desktop:
``pip install ai-edge-litert`` (Linux, macOS and Windows, Python 3.10 to 3.14).
``tflite-runtime`` and TensorFlow's own ``tf.lite`` are used when LiteRT isn't
there.
"""

try:
    import numpy as np
except ImportError as e:  # pragma: no cover - the message is the point
    raise ImportError("tflite needs numpy on CPython. Install it with:  pip install numpy") from e


def _interpreter_class():
    try:
        from ai_edge_litert.interpreter import Interpreter

        return Interpreter
    except ImportError:
        pass
    try:
        from tflite_runtime.interpreter import Interpreter

        return Interpreter
    except ImportError:
        pass
    try:
        import tensorflow as tf

        return tf.lite.Interpreter
    except ImportError:
        pass
    raise ImportError("tflite needs LiteRT on CPython. Install it with:  pip install ai-edge-litert")


_Interpreter = _interpreter_class()

# The firmware's dtype codes: the struct letters ulab uses.
_CODES = {np.uint8: "B", np.int8: "b", np.uint16: "H", np.int16: "h", np.float32: "f"}
_TYPES = {code: np.dtype(t) for t, code in _CODES.items()}


def _code(dtype):
    code = _CODES.get(np.dtype(dtype).type)
    if code is None:
        raise ValueError("unsupported tensor type %s" % (np.dtype(dtype),))
    return code


def _quantization(detail):
    scale, zero = detail["quantization"]
    # An unquantized tensor reports a scale of 0: it takes its values as they are.
    return float(scale) or 1.0, int(zero)


class Model:
    """A loaded model.

    Args:
        path (str): The ``.tflite`` file.
        postprocess (callable): Called as ``postprocess(model, inputs,
            outputs)`` by `predict`, which returns what it returns. Optional.
    """

    def __init__(self, path, *, postprocess=None):
        with open(path, "rb") as f:
            content = f.read()
        self._interpreter = _Interpreter(model_content=content)
        self._interpreter.allocate_tensors()
        ins = self._interpreter.get_input_details()
        outs = self._interpreter.get_output_details()
        self._inputs = [d["index"] for d in ins]
        self._outputs = [d["index"] for d in outs]
        self.len = len(content)
        self.ram = 0  # LiteRT sizes its own memory; there's no arena to report
        self.input_shape = tuple(tuple(int(n) for n in d["shape"]) for d in ins)
        self.input_scale = tuple(_quantization(d)[0] for d in ins)
        self.input_zero_point = tuple(_quantization(d)[1] for d in ins)
        self.input_dtype = tuple(_code(d["dtype"]) for d in ins)
        self.output_shape = tuple(tuple(int(n) for n in d["shape"]) for d in outs)
        self.output_scale = tuple(_quantization(d)[0] for d in outs)
        self.output_zero_point = tuple(_quantization(d)[1] for d in outs)
        self.output_dtype = tuple(_code(d["dtype"]) for d in outs)
        self.postprocess = postprocess

    def _input(self, i, item):
        shape, code = self.input_shape[i], self.input_dtype[i]
        tensor = np.zeros(shape, dtype=_TYPES[code])
        if callable(item):
            raw = bytearray(tensor.nbytes)
            item(raw, shape, ord(code))
            return np.frombuffer(raw, dtype=tensor.dtype).reshape(shape)
        values = np.asarray(item, dtype=np.float32)
        if values.size != tensor.size:
            raise ValueError("Input shape does not match model input")
        if code == "f":
            return values.reshape(shape).astype(np.float32)
        # Quantized as the firmware does it: scaled, offset and truncated.
        q = values.reshape(shape) / self.input_scale[i] + self.input_zero_point[i]
        return q.astype(np.int64).astype(tensor.dtype)

    def predict(self, inputs, *, callback=None):
        """Run the model once.

        Args:
            inputs (list): One item per input tensor: an array, quantized to
                the tensor's type, or a callable ``fill(buf, shape, dtype)``
                that writes the tensor's raw bytes into ``buf``.
            callback (callable): Used instead of ``postprocess`` this once.

        Returns:
            list: One numpy array per output, in the model's own dtype and
            quantized values; or what the post-processing callback returned.
        """
        if not isinstance(inputs, list):
            raise ValueError("Expected a list of inputs")
        if len(inputs) != len(self._inputs):
            raise ValueError("Wrong number of inputs")
        interpreter = self._interpreter
        for i, item in enumerate(inputs):
            interpreter.set_tensor(self._inputs[i], self._input(i, item))
        interpreter.invoke()
        output = [interpreter.get_tensor(index).copy() for index in self._outputs]
        post = callback or self.postprocess
        if post is not None:
            return post(self, inputs, output)
        return output

    def deinit(self):
        """Free the model and its interpreter."""
        self._interpreter = None
