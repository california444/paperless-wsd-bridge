import importlib.util
import sys
from pathlib import Path

import pytest
from PIL import Image

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
import wsd_scan__events as events  # noqa: E402
import wsd_scan__structures as structures  # noqa: E402


def page():
    """A page whose upper half is dark, so that a rotated page is recognizable."""
    img = Image.new("RGB", (64, 96), "white")
    img.paste("black", (0, 0, 64, 48))
    return img


def scan(monkeypatch, tmp_path, input_src, count, **options):
    """Run a complete scan against a simulated scanner. Returns for each page: is it rotated?"""
    ticket = structures.ScanTicket()
    ticket.doc_params = structures.DocumentParams()
    ticket.doc_params.front = structures.MediaSide()
    ticket.doc_params.back = structures.MediaSide()
    pages = [page() for _ in range(count)] + [Image.NONE]
    ops = events.wsd_scan__operations
    monkeypatch.setattr(ops, "wsd_get_scanner_elements", lambda host: (None, None, None, ticket))
    monkeypatch.setattr(ops, "wsd_create_scan_job", lambda *args: object())
    monkeypatch.setattr(ops, "wsd_retrieve_image", lambda *args: pages.pop(0))
    profile = {"id": "scan", "name": "Scan", "input_src": input_src, "paper_size": "A4",
               "resolution": 300, "image_format": "jpeg", "quality": 85, "use_pdf": False,
               "send_email": False, "validate_scan_ticket": False,
               "spool": {"root": str(tmp_path)}, **options}
    monkeypatch.setitem(events.host_map, "ctx", None)
    monkeypatch.setitem(events.token_map, "ctx", "token")
    monkeypatch.setitem(events.profile_map, "ctx", profile)

    events.device_initiated_scan_worker("ctx", "1", "scan")

    rotated = []
    for path in sorted(tmp_path.rglob("*.jpeg")):
        with Image.open(path) as img:
            rotated.append(img.convert("L").getpixel((32, 10)) > 128)
    return rotated


def test_duplex_rotates_only_back_sides(monkeypatch, tmp_path):
    assert scan(monkeypatch, tmp_path, "ADFDuplex", 4, rotate_backs=180) == [
        False, True, False, True]


@pytest.mark.parametrize("options", [{}, {"rotate_backs": 0}])
def test_duplex_unchanged_by_default(monkeypatch, tmp_path, options):
    assert scan(monkeypatch, tmp_path, "ADFDuplex", 4, **options) == [False] * 4


@pytest.mark.parametrize("input_src, count", [("ADF", 4), ("Auto", 4), ("Platen", 1)])
def test_single_sided_scan_unchanged(monkeypatch, tmp_path, input_src, count):
    assert scan(monkeypatch, tmp_path, input_src, count, rotate_backs=180) == [False] * count


def test_manual_duplex_unchanged(monkeypatch, tmp_path):
    assert scan(monkeypatch, tmp_path, "ADFDuplex", 4, rotate_backs=180,
                manual_duplex={"enabled": True, "role": "fronts"}) == [False] * 4


@pytest.fixture
def read_profiles(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("wsd_scan_main", SRC / "wsd-scan.py")
    main = importlib.util.module_from_spec(spec)
    # The module installs handlers on import, which must not affect the test run
    monkeypatch.setattr("signal.signal", lambda *args: None)
    monkeypatch.setattr("atexit.register", lambda *args: None)
    spec.loader.exec_module(main)

    def read(line):
        (tmp_path / "duplex.yaml").write_text("id: duplex\n" + line + "\n")
        return main.read_profiles_from_yaml(str(tmp_path))
    return read


@pytest.mark.parametrize("line", ["", "rotate_backs: 0", "rotate_backs: 180"])
def test_valid_values_are_accepted(read_profiles, line):
    assert len(read_profiles(line)) == 1


@pytest.mark.parametrize("value", ["90", "-180", "true", "false", "'180'", "", "[180]"])
def test_invalid_values_are_reported_at_startup(read_profiles, value):
    with pytest.raises(RuntimeError, match="duplex.yaml: rotate_backs must be 0 or 180"):
        read_profiles("rotate_backs: " + value)
