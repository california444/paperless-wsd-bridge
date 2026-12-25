#!/usr/bin/env python3
# -*- encoding: utf-8 -*-
"""Logs once at startup which build is running and how the bridge is configured."""

import os
import platform
import sys
from urllib.parse import unquote, urlsplit

import post_scan
import presence

APP_NAME = "Paperless WSD Bridge"

UPLOAD_TARGETS = {
    "paperless_api": "Paperless",
    "nextcloud_webdav": "Nextcloud",
}


def format_startup_banner(*, version, python_version, platform_name, base_image, revision,
                          scanner_host, scanner_online, presence_interval_seconds,
                          renew_interval_seconds, profiles, nextcloud, pending,
                          nextcloud_missing=()):
    """
    Build the startup banner as a list of lines. Pure function, so that the format can be
    tested without starting the bridge. Never pass secrets in: nothing here may log them.

    :param scanner_online: True, False, or None if the check failed
    :param profiles: list of (name, input source, upload target) tuples
    :param nextcloud: dict with server, user, folder and password_set, or None
    :param nextcloud_missing: names of unset variables that a Nextcloud profile needs
    :param pending: number of documents waiting for upload, or None if unknown
    """
    lines = ["%s %s gestartet" % (APP_NAME, version or "unbekannt")]

    runtime = ["Python %s" % python_version, platform_name]
    if base_image:
        runtime.append("Image %s" % base_image)
    if revision:
        runtime.append("Commit %s" % revision[:7])
    lines.append("  Laufzeit  : %s" % ", ".join(runtime))

    if scanner_online is None:
        state = "Zustand unbekannt"
    else:
        state = "ist an" if scanner_online else "ist aus"
    ping = ("Ping alle %d s" % presence_interval_seconds
            if presence_interval_seconds > 0 else "Ping aus")
    lines.append("  Drucker   : %s %s, %s, Verlängerung alle %d s" %
                 (scanner_host, state, ping, renew_interval_seconds))

    for name, source, target in profiles:
        lines.append("  Profil    : %s (%s -> %s)" % (name, source, target))

    if nextcloud:
        text = "%s, Benutzer %s, Ordner %s" % (
            nextcloud["server"], nextcloud["user"], nextcloud["folder"])
        if not nextcloud.get("password_set", True):
            text += ", App-Passwort fehlt"
        lines.append("  Nextcloud : %s" % text)
    elif nextcloud_missing:
        lines.append("  Nextcloud : nicht konfiguriert, es fehlt %s" % ", ".join(nextcloud_missing))
    else:
        lines.append("  Nextcloud : nicht konfiguriert")

    if pending is None:
        lines.append("  Ausstehend: unbekannt")
    else:
        lines.append("  Ausstehend: %d %s" % (pending, "PDF" if pending == 1 else "PDFs"))

    return lines


def upload_target(profile):
    post = profile.get("post_scan", {}) or {}
    kind = post.get("type", "none")
    if not post.get("enabled", False) or kind == "none":
        return "kein Upload"
    return UPLOAD_TARGETS.get(kind, kind)


def describe_nextcloud(url, user, password_set=True):
    """Split a WebDAV folder URL into server and folder. Returns None if url or user is missing."""
    if not url or not user:
        return None
    parts = urlsplit(url)
    path = unquote(parts.path).strip("/")
    prefix = "remote.php/dav/files/%s" % user
    if path == prefix or path.startswith(prefix + "/"):
        folder = path[len(prefix):].strip("/") or "/"
    else:
        folder = "/" + path
    return {"server": parts.hostname or url, "user": user, "folder": folder,
            "password_set": password_set}


def _nextcloud_env_names(profiles):
    """Variable names of the first Nextcloud profile, and whether any profile uses Nextcloud."""
    for profile in profiles:
        post = profile.get("post_scan", {}) or {}
        if post.get("enabled", False) and post.get("type") == "nextcloud_webdav":
            return (post.get("url_env", "NEXTCLOUD_WEBDAV_URL"),
                    post.get("user_env", "NEXTCLOUD_USER"),
                    post.get("password_env", "NEXTCLOUD_APP_PASSWORD")), True
    return ("NEXTCLOUD_WEBDAV_URL", "NEXTCLOUD_USER", "NEXTCLOUD_APP_PASSWORD"), False


def count_pending(profiles):
    ready_dirs = {post_scan.spool_config(profile)["ready"] for profile in profiles}
    count = 0
    for ready_dir in ready_dirs:
        if ready_dir.exists():
            count += sum(1 for path in ready_dir.iterdir()
                         if path.suffix.lower() in post_scan.DOCUMENT_EXTENSIONS)
    return count


def _safe(func, default=None):
    try:
        return func()
    except Exception as exc:
        print("Startup status check failed: %s" % exc, flush=True)
        return default


def log_startup_status(args, profiles):
    """Print the banner. Must never stop the bridge from starting."""
    try:
        env_names, nextcloud_used = _nextcloud_env_names(profiles)
        url_env, user_env, password_env = env_names
        # Only names are listed, never values
        missing = [name for name in (url_env, user_env) if not os.environ.get(name)]
        target = args.target
        lines = format_startup_banner(
            version=os.environ.get("APP_VERSION", ""),
            python_version=platform.python_version(),
            platform_name="%s/%s" % (sys.platform, platform.machine()),
            base_image=os.environ.get("APP_BASE_IMAGE", ""),
            revision=os.environ.get("APP_REVISION", ""),
            scanner_host=_safe(lambda: urlsplit(target).hostname, target) or target,
            scanner_online=_safe(lambda: presence.is_reachable(target)),
            presence_interval_seconds=args.presence_interval_seconds,
            renew_interval_seconds=args.renew_interval_seconds,
            profiles=[(p.get("name", p.get("id", "?")), p.get("input_src", "?"), upload_target(p))
                      for p in profiles],
            nextcloud=_safe(lambda: describe_nextcloud(os.environ.get(url_env),
                                                       os.environ.get(user_env),
                                                       bool(os.environ.get(password_env)))),
            pending=_safe(lambda: count_pending(profiles)),
            nextcloud_missing=missing if nextcloud_used else (),
        )
        for line in lines:
            print(line, flush=True)
    except Exception as exc:
        print("Startup banner failed: %s" % exc, flush=True)
