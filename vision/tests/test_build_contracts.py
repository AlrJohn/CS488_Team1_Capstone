"""Verify build inputs, identities and overwrite protection with framework adapters.

These checks exercise our orchestration code. They do not train a model, export
a real graph or compile a real HEF; those operations need their platform tools.

CS488 Capstone, Team 1.
"""

from contextlib import nullcontext
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

VISION = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VISION))
from common import torch_support


def load_tool(name):
    """Import a repository build command without invoking its main function."""
    spec = importlib.util.spec_from_file_location(
        "build_test_" + name, VISION / "tools" / (name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call_tool(monkeypatch, module, *arguments):
    """Supply exact CLI arguments to a build entry point."""
    monkeypatch.setattr(sys, "argv", [module.__file__, *map(str, arguments)])
    return module.main()


def test_prepare_calibration_pixels_hash_and_overwrite_guard(tmp_path, monkeypatch):
    """Only supplied training images enter the exported RGB tensor and manifest."""
    module = load_tool("prepare_calibration")
    images = tmp_path / "train"
    images.mkdir()
    cv2.imwrite(str(images / "red.png"), np.full((320, 640, 3), (0, 0, 240), np.uint8))
    (images / "notes.txt").write_text("ignored")
    output = tmp_path / "calibration.npy"
    call_tool(monkeypatch, module, "--train-images", images, "--output", output)
    values = np.load(output)
    assert values.shape == (1, 320, 640, 3) and values[0, 0, 0].tolist() == [240, 0, 0]
    metadata = json.loads(output.with_suffix(".json").read_text())
    assert metadata["sources"][0]["path"] == "red.png"
    assert metadata["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, "--train-images", images, "--output", output)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, "--train-images", empty, "--output", tmp_path / "empty.npy")
    (images / "red.png").write_bytes(b"broken image")
    with pytest.raises(ValueError, match="Cannot read"):
        call_tool(monkeypatch, module, "--train-images", images, "--output", tmp_path / "bad.npy")


def test_model_identity_verification_preserves_baseline(tmp_path, monkeypatch):
    """Detect changed checkpoint bytes and a HEF linked to a different checkpoint."""
    module = load_tool("verify_models")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    (tmp_path / "models").mkdir()
    checkpoint = tmp_path / "models/can-camera-v1.pt"
    hef = tmp_path / "models/can-camera-v1.hef"
    checkpoint.write_bytes(b"checkpoint")
    hef.write_bytes(b"hef")
    checkpoint.with_suffix(".json").write_text(
        json.dumps(dict(sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest()))
    )
    metadata = dict(
        sha256=hashlib.sha256(hef.read_bytes()).hexdigest(),
        source_checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
    )
    hef.with_suffix(".hef.json").write_text(json.dumps(metadata))
    module.main()
    metadata["source_checkpoint_sha256"] = "wrong"
    hef.with_suffix(".hef.json").write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="share"):
        module.main()
    hef.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed model"):
        module.main()


def test_compiler_platform_contract_manifest_and_checksums(tmp_path, monkeypatch):
    """Compile through a fake SDK and check exactly which inputs and identity we retain."""
    module = load_tool("compile_hailo")
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: None)
    call_tool(monkeypatch, module)
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, "--run")
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(module.importlib.metadata, "version", lambda name: "3.34.0")
    monkeypatch.setattr(module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(module.platform, "machine", lambda: "x86_64")
    runner = Mock()
    runner.compile.return_value = b"fake compiled graph"
    monkeypatch.setitem(
        sys.modules, "hailo_sdk_client", SimpleNamespace(ClientRunner=Mock(return_value=runner))
    )
    onnx = tmp_path / "graph.onnx"
    onnx.write_bytes(b"graph")
    onnx.with_suffix(".onnx.json").write_text(
        json.dumps(
            dict(
                sha256=hashlib.sha256(onnx.read_bytes()).hexdigest(),
                source_sha256="original",
                outputs={},
            )
        )
    )
    calibration = tmp_path / "calibration.npy"
    np.save(calibration, np.zeros((1, 320, 640, 3), np.uint8))
    calibration.with_suffix(".json").write_text(
        json.dumps(dict(sha256=hashlib.sha256(calibration.read_bytes()).hexdigest()))
    )
    output = tmp_path / "result.hef"
    arguments = ("--run", "--onnx", onnx, "--calibration", calibration, "--output", output)
    call_tool(monkeypatch, module, *arguments)
    assert output.read_bytes() == runner.compile.return_value
    assert runner.optimize.call_args.args[0].dtype == np.uint8
    metadata = json.loads(output.with_suffix(".hef.json").read_text())
    assert metadata["source_checkpoint_sha256"] == "original"
    assert metadata["hardware_validated"] is False
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, *arguments)
    onnx.write_bytes(b"changed")
    with pytest.raises(ValueError, match="ONNX checksum"):
        call_tool(monkeypatch, module, *arguments[:-1], tmp_path / "new.hef")


def test_export_metadata_and_no_overwrite(tmp_path, monkeypatch):
    """Keep raw output names, fixed export dimensions and source-checkpoint identity."""
    module = load_tool("export_onnx")
    checkpoint = tmp_path / "can.pt"
    checkpoint.write_bytes(b"source")
    output = tmp_path / "can.onnx"
    net = Mock()
    net.cpu.return_value = net
    net.return_value = [np.zeros((1, 1)) for _ in module.OUTPUT_NAMES]
    export = Mock(side_effect=lambda net, image, path, **kwargs: Path(path).write_bytes(b"onnx"))
    torch = SimpleNamespace(
        zeros=lambda *shape: np.zeros(shape),
        inference_mode=nullcontext,
        onnx=SimpleNamespace(export=export),
    )
    monkeypatch.setattr(module, "setup", lambda: torch)
    monkeypatch.setattr(module, "raw_model", lambda path: net)
    onnx = SimpleNamespace(
        load=Mock(),
        checker=SimpleNamespace(check_model=Mock()),
        helper=SimpleNamespace(set_model_props=Mock()),
        save=Mock(),
    )
    monkeypatch.setitem(sys.modules, "onnx", onnx)
    call_tool(monkeypatch, module, "--model", checkpoint, "--output", output)
    assert export.call_args.kwargs["output_names"] == module.OUTPUT_NAMES
    assert export.call_args.args[1].shape == (1, 3, 320, 640)
    metadata = json.loads(output.with_suffix(".onnx.json").read_text())
    assert metadata["source_sha256"] == hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    assert len(metadata["outputs"]) == 10
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, "--model", checkpoint, "--output", output)


def test_training_split_and_candidate_protection(tmp_path, monkeypatch):
    """Keep held-out locations separate and save a candidate rather than replacing the shipped model."""
    module = load_tool("train_segmenter")
    base = tmp_path / "base.pt"
    base.write_bytes(b"base")
    data = tmp_path / "data.yaml"
    output = tmp_path / "candidate"
    data.write_text(json.dumps(dict(names=["can"], train="train", val="val", test="test")))
    monkeypatch.setitem(sys.modules, "yaml", SimpleNamespace(safe_load=json.loads))
    monkeypatch.setattr(torch_support, "setup", Mock())
    model = Mock(names={0: "can"}, task="segment")
    model.train.side_effect = lambda **kwargs: (
        (output / "weights").mkdir(parents=True),
        (output / "weights/best.pt").write_bytes(b"trained"),
    )
    safe = SimpleNamespace(loading=lambda path: nullcontext())
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=Mock(return_value=model)))
    monkeypatch.setitem(sys.modules, "ultralytics.nn.tasks", SimpleNamespace(_SafeLoad=safe))
    monkeypatch.setitem(
        sys.modules,
        "ultralytics.utils.torch_utils",
        SimpleNamespace(strip_optimizer=lambda best, s: Path(s).write_bytes(best.read_bytes())),
    )
    arguments = ("--data", data, "--base", base, "--output", output, "--epochs", "1")
    call_tool(monkeypatch, module, *arguments)
    assert base.read_bytes() == b"base"
    metadata = json.loads((output / "can-candidate.json").read_text())
    assert not metadata["test_used"] and model.train.call_args.kwargs["epochs"] == 1
    with pytest.raises(SystemExit):
        call_tool(monkeypatch, module, *arguments)
    data.write_text(json.dumps(dict(names=["can"], train="same", val="same")))
    with pytest.raises(SystemExit):
        call_tool(
            monkeypatch, module, "--data", data, "--base", base, "--output", tmp_path / "other"
        )


def test_restricted_loading_and_raw_head_hook_order(monkeypatch):
    """Require restricted loading and expose all ten heads in the export's fixed order."""

    class Module:
        """Small module interface sufficient to exercise our hook wrapper."""

        def __init__(self):
            """Initialize the fake module without native tensor allocation."""

        def eval(self):
            """Retain the module when inference mode is selected."""
            return self

    class Hook:
        """Record and invoke one registered forward hook."""

        def __init__(self, value):
            """Keep a distinct marker for this raw tensor."""
            self.value = value

        def register_forward_hook(self, callback):
            """Save the callback supplied by RawHeads."""
            self.callback = callback

        def run(self):
            """Publish this layer's marker through its registered hook."""
            self.callback(self, (), self.value)

    head = SimpleNamespace(nc=1, nm=32, reg_max=16)
    for kind, attribute in (("box", "cv2"), ("score", "cv3"), ("coeff", "cv4")):
        setattr(head, attribute, [Hook(f"{kind}_s{stride}") for stride in (8, 16, 32)])
    head.proto = Hook("proto")

    class Network:
        """Invoke every head hook without substituting the wrapper under test."""

        model = [head]

        def float(self):
            """Retain a float network representation."""
            return self

        def eval(self):
            """Return the inference network."""
            return self

        def fuse(self, verbose=False):
            """Accept the inference fuse option."""

        def __call__(self, image):
            """Publish all head values in intentionally different traversal order."""
            for layers in (head.cv2, head.cv3, head.cv4, [head.proto]):
                for layer in layers:
                    layer.run()

    torch = SimpleNamespace(set_num_threads=Mock(), nn=SimpleNamespace(Module=Module))
    safe = SimpleNamespace(SUPPORTED=True, restricted=lambda: True)
    settings = dict(sync=True, wandb=True)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "ultralytics",
        SimpleNamespace(settings=settings, YOLO=lambda path: SimpleNamespace(model=Network())),
    )
    monkeypatch.setitem(sys.modules, "ultralytics.nn.tasks", SimpleNamespace(_SafeLoad=safe))
    for key in (
        "YOLO_CONFIG_DIR",
        "MPLCONFIGDIR",
        "TORCH_HOME",
        "ULTRALYTICS_SAFE_LOAD",
        "TORCH_FORCE_WEIGHTS_ONLY_LOAD",
        "YOLO_AUTOINSTALL",
        "WANDB_MODE",
    ):
        monkeypatch.setenv(key, "")
    assert torch_support.setup() is torch
    assert settings == dict(sync=False, wandb=False)
    torch.set_num_threads.assert_called_with(4)
    wrapper = torch_support.raw_model("fake.pt")
    assert wrapper.forward(None) == tuple(torch_support.OUTPUT_NAMES)
    head.nc = 2
    with pytest.raises(ValueError, match="architecture"):
        torch_support.raw_model("wrong.pt")
    safe.SUPPORTED = False
    with pytest.raises(RuntimeError, match="Restricted"):
        torch_support.setup()
