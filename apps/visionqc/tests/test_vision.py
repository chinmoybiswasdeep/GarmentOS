"""The vision pieces on their own: metrics, policy, image checks, and the fitted model on real images."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from visionqc.vision.image import QualityLimits, decode, quality_problems
from visionqc.vision.inspector import Inspector
from visionqc.vision.metrics import auroc, average_precision
from visionqc.vision.patchcore import INPUT, LAYERS, Features
from visionqc.vision.policy import ACCEPT, REJECT, REVIEW, Policy

BACKBONE = Path(__file__).resolve().parents[3] / ".tools/models/vision"


def test_auroc_and_average_precision_by_hand():
    assert auroc([0.9, 0.8, 0.3, 0.1], [1, 1, 0, 0]) == 1.0
    assert auroc([0.1, 0.3, 0.8, 0.9], [1, 1, 0, 0]) == 0.0
    assert auroc([0.5, 0.5], [1, 0]) == 0.5  # a tie counts half
    assert average_precision([0.9, 0.8, 0.7, 0.1], [1, 0, 1, 0]) == pytest.approx((1 + 2 / 3) / 2)


def test_policy_thresholds_come_from_validation_scores():
    good = [0.1, 0.2, 0.3, 0.85]
    bad = [0.4, 0.7, 0.8, 0.9, 1.0]
    p = Policy.calibrate(good, bad, target_recall=0.8)
    assert p.review_from == 0.7  # the highest line that still catches 4 of 5 validation defects
    assert p.reject_from == round(0.85 * 1.0001, 6)  # just above every good validation image
    assert [p.decide(x) for x in (0.65, 0.75, 0.9)] == [ACCEPT, REVIEW, REJECT]


def test_policy_never_rejects_below_review():
    p = Policy.calibrate([0.1, 0.2], [0.05, 0.9], target_recall=1.0)
    assert p.reject_from >= p.review_from


def test_unreadable_and_unusable_images_are_refused(fabric):
    from visionqc.vision.image import BadImage

    with pytest.raises(BadImage):
        decode(b"not an image")
    good = decode((fabric / "images/train/jersey-r01-001.png").read_bytes())
    limits = QualityLimits(min_sharpness=0.5 * float(cv2.Laplacian(good, cv2.CV_32F).var()))
    assert quality_problems(good, limits) == []
    assert "Out of focus or blurred" in quality_problems(cv2.GaussianBlur(good, (0, 0), 3), limits)
    assert "Too dark" in quality_problems(good * 0.1, limits)
    assert "No visible texture (blank or covered lens)" in quality_problems(np.full_like(good, 0.5), limits)
    assert "Smaller than 128 pixels on a side" in quality_problems(good[:64, :64], limits)


def test_cut_backbone_gives_the_same_features_as_the_full_network(models_dir):
    """The feature file is the backbone with its classifier cut off; the cut must not change the numbers."""
    import onnx
    import onnxruntime as ort

    full = onnx.load(str(BACKBONE / "resnet18-v1-7.onnx"))
    full.graph.output.extend(
        onnx.helper.make_tensor_value_info(n, onnx.TensorProto.FLOAT, None) for n in LAYERS
    )
    x = np.random.default_rng(0).normal(size=(1, 3, INPUT, INPUT)).astype(np.float32)
    reference = ort.InferenceSession(full.SerializeToString()).run(list(LAYERS), {"data": x})
    extractor = next(models_dir.glob("features-*.onnx"))
    cut = Features(extractor).session.run(list(LAYERS), {"data": x})
    for a, b in zip(reference, cut, strict=True):
        assert a.shape == b.shape
        assert np.allclose(a, b, atol=1e-5)


def test_fitted_model_scores_holes_above_good_fabric(models_dir, fabric, labels):
    """Real inference with the small test model: holes are the easiest defect and must stand out."""
    insp = Inspector(models_dir)
    rows = [r for r in labels if r["split"] == "test" and r["defect"] in (None, "hole")]
    scores = [insp.model.score(decode((fabric / r["image"]).read_bytes()))[0] for r in rows]
    assert auroc(scores, [1 if r["defect"] else 0 for r in rows]) > 0.9


def test_inspection_result_has_a_heat_map_and_a_decision(models_dir, fabric):
    insp = Inspector(models_dir)
    r = insp.inspect((fabric / "images/test/jersey-r17-003.png").read_bytes())
    assert r.status == "SCORED" and r.decision in (ACCEPT, REVIEW, REJECT)
    heat = cv2.imdecode(np.frombuffer(r.heatmap_png, np.uint8), cv2.IMREAD_UNCHANGED)
    assert heat.shape == (256, 256, 4)  # colour plus transparency, the size of the image


def test_blurred_image_gets_no_score(models_dir, fabric):
    img = cv2.imread(str(fabric / "images/test/jersey-r17-003.png"))
    ok, png = cv2.imencode(".png", cv2.GaussianBlur(img, (0, 0), 3))
    r = Inspector(models_dir).inspect(png.tobytes())
    assert r.status == "UNUSABLE" and r.score is None and r.decision is None
    assert "Out of focus or blurred" in r.problems


def test_a_picture_too_large_is_refused_from_its_header_before_decoding(fabric):
    import struct
    import zlib

    from visionqc.vision.image import BadImage, declared_size, decode

    real = cv2.imencode(".png", cv2.imread(str(fabric / "images/test/jersey-r17-003.png")))[1].tobytes()
    assert declared_size(real) == (cv2.imread(str(fabric / "images/test/jersey-r17-003.png")).shape[1::-1])
    jpeg = cv2.imencode(".jpg", cv2.imread(str(fabric / "images/test/jersey-r17-003.png")))[1].tobytes()
    assert declared_size(jpeg) == declared_size(real)

    def png(width: int, height: int) -> bytes:  # a header that claims the size, and a tiny body
        def chunk(kind: bytes, body: bytes) -> bytes:
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

        ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"\0"))
            + chunk(b"IEND", b"")
        )

    with pytest.raises(BadImage, match="100000 x 100000 pixels"):
        decode(png(100_000, 100_000))
    with pytest.raises(BadImage, match="limit is 10000 on a side"):
        decode(png(9_000, 9_000))  # 81 million pixels


def test_a_jpeg_cannot_hide_its_size_behind_fill_bytes_and_unknown_formats_are_refused():
    """Audit F4: a fill byte after the start marker stopped the header walk, and the picture was decoded unchecked."""
    from visionqc.vision.image import BadImage, declared_size, decode

    wide = np.full((200, 12_000), 128, np.uint8)
    jpeg = cv2.imencode(".jpg", wide)[1].tobytes()
    padded = jpeg[:2] + b"\xff" + jpeg[2:]  # fill bytes before a marker are legal JPEG
    assert declared_size(padded) == (12_000, 200)
    with pytest.raises(BadImage, match="12000 x 200 pixels"):
        decode(padded)
    bmp = cv2.imencode(".bmp", np.full((200, 200), 128, np.uint8))[1].tobytes()
    with pytest.raises(BadImage, match="Only PNG and JPEG"):
        decode(bmp)
