"""Check framework input contracts and cleanup without accelerator hardware.

CS488 Capstone, Team 1.
"""

from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

VISION = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(VISION), str(VISION / "pi")]
from yardspi import backends


def test_onnx_nchw_normalization_and_shape_rejection(monkeypatch):
    """ONNX receives contiguous RGB floats in 0–1, with the declared dimensions."""
    session = Mock()
    session.get_inputs.return_value = [SimpleNamespace(shape=[1, 3, 32, 64], name="images")]
    session.get_outputs.return_value = [SimpleNamespace(name="score")]
    session.run.return_value = [np.array([1])]
    runtime = SimpleNamespace(SessionOptions=Mock, InferenceSession=Mock(return_value=session))
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    decoder = Mock(return_value=("masks", "boxes"))
    monkeypatch.setattr(backends, "decode", decoder)
    engine = backends.OnnxBackend("model.onnx", dict(height=32, width=64))
    frame = np.full((32, 64, 3), (0, 0, 255), np.uint8)
    masks, boxes, times = engine.predict(frame)
    tensor = session.run.call_args.args[1]["images"]
    assert tensor.shape == (1, 3, 32, 64) and tensor.dtype == np.float32
    assert tensor.flags.c_contiguous and tensor[0, 0, 0, 0] == 1
    assert tensor[0, 2, 0, 0] == 0
    assert (masks, boxes) == ("masks", "boxes") and times["inference_ms"] >= 0
    assert set(decoder.call_args.args[0]) == {"score"}
    engine.close()
    session.get_inputs.return_value[0].shape = [1, 3, 64, 64]
    with pytest.raises(ValueError, match="contract"):
        backends.OnnxBackend("wrong.onnx", dict(height=32, width=64))


@pytest.mark.parametrize("failure", [None, "groups", "shape", "identity", "contract", "stream"])
def test_hailo_nhwc_range_and_all_resource_cleanup(tmp_path, monkeypatch, failure):
    """Reject incompatible HEFs and release opened streams on every startup failure."""
    path = tmp_path / "test.hef"
    path.write_bytes(b"simulated HEF identity")
    metadata = dict(
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        architecture="hailo8",
        input=dict(layout="NHWC", range=[0, 255], order="RGB", shape=[1, 32, 64, 3]),
    )
    if failure == "identity":
        metadata["sha256"] = "wrong"
    if failure == "contract":
        metadata["input"]["range"] = [0, 1]
    path.with_suffix(".hef.json").write_text(json.dumps(metadata))
    group = Mock()
    activation = Mock()
    activation.__enter__ = Mock(return_value=activation)
    activation.__exit__ = Mock(return_value=False)
    group.activate.return_value = activation
    device = Mock()
    device.__enter__ = Mock(return_value=device)
    device.__exit__ = Mock(return_value=False)
    device.configure.return_value = [] if failure == "groups" else [group]
    stream = Mock()
    stream.__enter__ = Mock(return_value=stream)
    stream.__exit__ = Mock(return_value=False)
    if failure == "stream":
        stream.__enter__.side_effect = RuntimeError("stream failed")
    stream.infer.return_value = {"score": np.array([1])}
    hef = Mock()
    hef.get_input_vstream_infos.return_value = [
        SimpleNamespace(name="images", shape=(32, 32 if failure == "shape" else 64, 3))
    ]
    params = lambda *args, **kwargs: {
        "stream": SimpleNamespace(user_buffer_format=SimpleNamespace(order=None))
    }
    platform = SimpleNamespace(
        HEF=Mock(return_value=hef),
        VDevice=Mock(return_value=device),
        ConfigureParams=SimpleNamespace(create_from_hef=Mock()),
        HailoStreamInterface=SimpleNamespace(PCIe="pcie"),
        InferVStreams=Mock(return_value=stream),
        InputVStreamParams=SimpleNamespace(make=params),
        OutputVStreamParams=SimpleNamespace(make=params),
        FormatType=SimpleNamespace(FLOAT32="float"),
        FormatOrder=SimpleNamespace(NHWC="nhwc"),
    )
    monkeypatch.setitem(sys.modules, "hailo_platform", platform)
    decoder = Mock(return_value=("masks", "boxes"))
    monkeypatch.setattr(backends, "decode", decoder)
    if failure:
        with pytest.raises((ValueError, RuntimeError)):
            backends.HailoBackend(path, dict(height=32, width=64))
        if failure in ("groups", "shape", "stream"):
            device.__exit__.assert_called_once()
        else:
            platform.VDevice.assert_not_called()
        return
    engine = backends.HailoBackend(path, dict(height=32, width=64))
    masks, boxes, timing = engine.predict(np.full((32, 64, 3), (0, 0, 255), np.uint8))
    tensor = stream.infer.call_args.args[0]["images"]
    assert tensor.shape == (1, 32, 64, 3) and tensor.dtype == np.float32
    assert tensor[0, 0, 0].tolist() == [255, 0, 0]
    assert decoder.call_args.kwargs["layout"] == "NHWC"
    engine.close()
    stream.__exit__.assert_called_once()
    activation.__exit__.assert_called_once()
    device.__exit__.assert_called_once()
