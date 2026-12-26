"""16-bit and float pictures (scanners, Lightroom, science tools) must not turn white."""
import numpy as np
import pytest
from PIL import Image

from dragshift import convert


def ramp(tmp_path, kind):
    a = np.tile(np.linspace(0, 65535, 256), (64, 1))
    p = tmp_path / f"scan-{kind}.{'png' if kind == 'png16' else 'tif'}"
    if kind in ("png16", "tif16"):
        Image.fromarray(a.astype(np.uint16)).save(p)
    elif kind == "tif16-big-endian":
        Image.frombytes("I;16B", (256, 64), a.astype(">u2").tobytes()).save(p)
    elif kind == "int32":
        Image.fromarray(a.astype(np.int32)).save(p)
    elif kind == "float01":
        Image.fromarray((a / 65535).astype(np.float32)).save(p)
    return p


KINDS = ["png16", "tif16", "tif16-big-endian", "int32", "float01"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("opener", [convert.open_image, convert.open_preview])
def test_keeps_its_greys(tmp_path, kind, opener):
    got = np.asarray(opener(ramp(tmp_path, kind)).convert("L")).astype(int)
    want = np.arange(256)
    assert abs(got[10] - want).max() <= 2


@pytest.mark.parametrize("kind", KINDS)
def test_jpg_is_not_white(tmp_path, kind):
    out = convert.convert(ramp(tmp_path, kind), "image", "JPG")[0]
    assert 120 < np.asarray(Image.open(out).convert("L")).mean() < 135


def test_dark_scan_stays_dark(tmp_path):
    p = tmp_path / "dark.png"
    Image.fromarray(np.full((40, 40), 6000, np.uint16)).save(p)
    assert abs(np.asarray(convert.open_image(p).convert("L")).mean() - 23) <= 1


def test_ordinary_pictures_unchanged(tmp_path):
    p = tmp_path / "c.png"
    Image.new("RGB", (20, 20), (12, 200, 90)).save(p)
    assert convert.open_image(p).getpixel((3, 3)) == (12, 200, 90)
