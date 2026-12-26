"""v1.1.1: CSV to JSON and YAML, 2:3 crop, text files saved the old Windows way."""
import json

import pytest

from dragshift import convert
from dragshift.util import UserError


def write(tmp_path, text, enc="utf-8", name="a.csv"):
    p = tmp_path / name
    p.write_bytes(text.encode(enc))
    return p


def test_old_windows_text_is_not_gibberish(tmp_path):
    for text in ("name,city\r\nJosé,Málaga\r\n", "name,city\r\nJosé,Málaga \r\n"):  # even and odd length
        for enc in ("cp1252", "utf-8", "utf-8-sig", "utf-16"):
            assert convert.read_text(write(tmp_path, text, enc)) == text, enc


@pytest.mark.parametrize("sep", [",", ";", "\t"])
def test_csv_to_json_and_yaml(tmp_path, sep):
    yaml = pytest.importorskip("yaml")
    text = "\r\n".join(sep.join(r) for r in [
        ["id", "note", "note", ""], ["00123", f'"a{sep} ""b""\nnext line"', "no", "x"], ["1.10", "é \U0001f600", "null"], []])
    src = write(tmp_path, text)
    want = [{"id": "00123", "note": f'a{sep} "b"\nnext line', "note 2": "no", "column 4": "x"},
            {"id": "1.10", "note": "é \U0001f600", "note 2": "null", "column 4": ""}]
    j, y = convert.convert(src, "text", "JSON")[0], convert.convert(src, "text", "YAML")[0]
    assert (j.name, y.name) == ("a.json", "a.yaml")
    assert json.loads(j.read_text(encoding="utf-8")) == want
    assert yaml.safe_load(y.read_text(encoding="utf-8")) == want


def test_csv_edges(tmp_path):
    yaml = pytest.importorskip("yaml")
    with pytest.raises(UserError):
        convert.convert(write(tmp_path, "\n\n"), "text", "JSON")
    only_head = write(tmp_path, "a,b\n", name="h.csv")
    assert json.loads(convert.convert(only_head, "text", "JSON")[0].read_text()) == []
    assert yaml.safe_load(convert.convert(only_head, "text", "YAML")[0].read_text()) == []
    odd = write(tmp_path, "a\nx\u2028y\x85z\n", name="o.csv")
    assert yaml.safe_load(convert.convert(odd, "text", "YAML")[0].read_text(encoding="utf-8")) == [{"a": "x\u2028y\x85z"}]


def test_menu_offers():
    assert convert.targets_for("text", ".csv") == ["PDF", "DOCX", "JSON", "YAML"]
    assert convert.targets_for("text", ".txt") == ["PDF", "DOCX"]


def test_crop_has_two_by_three():
    pytest.importorskip("PySide6")
    from dragshift.tools import CropWindow
    assert dict(CropWindow.RATIOS)["2:3"] == pytest.approx(2 / 3)
