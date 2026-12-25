import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import startup_banner  # noqa: E402
from startup_banner import describe_nextcloud, format_startup_banner  # noqa: E402

BASE = dict(
    version="0.1.6",
    python_version="3.15.3",
    platform_name="linux/aarch64",
    base_image="",
    revision="",
    scanner_host="192.168.0.37",
    scanner_online=False,
    presence_interval_seconds=30,
    renew_interval_seconds=600,
    profiles=[("Scan", "Auto", "Nextcloud"), ("Scan Duplex", "ADFDuplex", "Nextcloud")],
    nextcloud={"server": "cloud.example.com", "user": "scanner", "folder": "00_Scans",
               "password_set": True},
    pending=0,
)


def banner(**changes):
    return format_startup_banner(**{**BASE, **changes})


def test_matches_planned_layout():
    assert banner(base_image="python:3.15.3-slim-trixie",
                  revision="4f3c2b1a9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b") == [
        "Paperless WSD Bridge 0.1.6 gestartet",
        "  Laufzeit  : Python 3.15.3, linux/aarch64, Image python:3.15.3-slim-trixie, Commit 4f3c2b1",
        "  Drucker   : 192.168.0.37 ist aus, Ping alle 30 s, Verlängerung alle 600 s",
        "  Profil    : Scan (Auto -> Nextcloud)",
        "  Profil    : Scan Duplex (ADFDuplex -> Nextcloud)",
        "  Nextcloud : cloud.example.com, Benutzer scanner, Ordner 00_Scans",
        "  Ausstehend: 0 PDFs",
    ]


def test_image_and_commit_only_when_set_by_build():
    runtime = banner()[1]
    assert "Image" not in runtime and "Commit" not in runtime
    assert banner(version="")[0] == "Paperless WSD Bridge unbekannt gestartet"


def test_scanner_state_and_disabled_ping():
    assert "ist an" in banner(scanner_online=True)[2]
    assert "Zustand unbekannt" in banner(scanner_online=None)[2]
    assert "Ping aus" in banner(presence_interval_seconds=0)[2]


def test_nextcloud_missing_or_without_password():
    text = "\n".join(banner(nextcloud=None))
    assert "Nextcloud : nicht konfiguriert" in text
    assert banner(nextcloud=None, nextcloud_missing=["NEXTCLOUD_USER"])[5] == \
        "  Nextcloud : nicht konfiguriert, es fehlt NEXTCLOUD_USER"
    nc = {**BASE["nextcloud"], "password_set": False}
    assert banner(nextcloud=nc)[5].endswith("App-Passwort fehlt")


def test_pending_counts():
    assert banner(pending=1)[-1] == "  Ausstehend: 1 PDF"
    assert banner(pending=3)[-1] == "  Ausstehend: 3 PDFs"
    assert banner(pending=None)[-1] == "  Ausstehend: unbekannt"


def test_describe_nextcloud_url():
    assert describe_nextcloud(
        "https://cloud.example.com/remote.php/dav/files/scanner/Shared/00%20Scans/", "scanner") == {
        "server": "cloud.example.com", "user": "scanner", "folder": "Shared/00 Scans",
        "password_set": True}
    assert describe_nextcloud("https://dav.example.com/scans", "scanner")["folder"] == "/scans"
    assert describe_nextcloud("", "scanner") is None
    assert describe_nextcloud("https://cloud.example.com/x", None) is None


def test_log_never_shows_secrets_and_survives_failures(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("NEXTCLOUD_WEBDAV_URL",
                       "https://cloud.example.com/remote.php/dav/files/scanner/00_Scans")
    monkeypatch.setenv("NEXTCLOUD_USER", "scanner")
    monkeypatch.setenv("NEXTCLOUD_APP_PASSWORD", "top-secret-password")
    monkeypatch.setenv("PAPERLESS_API_TOKEN", "top-secret-token")

    def broken(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(startup_banner.presence, "is_reachable", broken)
    (tmp_path / "ready").mkdir()
    (tmp_path / "ready" / "scan.pdf").write_bytes(b"%PDF")
    profiles = [{"id": "scan", "name": "Scan", "input_src": "Auto",
                 "spool": {"root": str(tmp_path)},
                 "post_scan": {"enabled": True, "type": "nextcloud_webdav"}},
                {"id": "pl", "name": "Paperless", "input_src": "Platen",
                 "post_scan": {"enabled": True, "type": "paperless_api"}}]
    args = SimpleNamespace(target="http://192.168.0.37:80/WSD/DEVICE",
                           presence_interval_seconds=30, renew_interval_seconds=600)

    startup_banner.log_startup_status(args, profiles)
    out = capsys.readouterr().out

    assert "top-secret" not in out
    assert "192.168.0.37 Zustand unbekannt" in out
    assert "Profil    : Scan (Auto -> Nextcloud)" in out
    assert "Profil    : Paperless (Platen -> Paperless)" in out
    assert "Nextcloud : cloud.example.com, Benutzer scanner, Ordner 00_Scans" in out
    assert "Ausstehend: 1 PDF\n" in out


def test_log_names_missing_variable_of_nextcloud_profile(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("NEXTCLOUD_USER", "scanner")
    monkeypatch.delenv("SCAN_URL", raising=False)
    profiles = [{"id": "scan", "name": "Scan", "input_src": "Auto",
                 "spool": {"root": str(tmp_path)},
                 "post_scan": {"enabled": True, "type": "nextcloud_webdav", "url_env": "SCAN_URL"}}]
    args = SimpleNamespace(target="http://192.0.2.37/", presence_interval_seconds=0,
                           renew_interval_seconds=600)
    startup_banner.log_startup_status(args, profiles)
    assert "Nextcloud : nicht konfiguriert, es fehlt SCAN_URL\n" in capsys.readouterr().out


def test_log_survives_broken_profiles(capsys):
    args = SimpleNamespace(target="http://192.168.0.37/", presence_interval_seconds=0,
                           renew_interval_seconds=600)
    startup_banner.log_startup_status(args, [None])
    assert "Startup banner failed" in capsys.readouterr().out
