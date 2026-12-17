"""What a bridge running unseen in the background has to tell its owner.

  - A newer release on PyPI: one log line and a health finding a day, with what is new and
    the update command; a release its owner skipped is not told again, a newer one is. A
    version PyPI withdrew is told always. BRIDGE_UPDATE_CHECK=false turns the check off; it
    asks pypi.org (a container also hub.docker.com, whether the image is out), nothing else
    is sent.
  - Garmin's login expired: everything stops until someone signs in again, and nobody
    reads a log file. One NOTE in the Intervals calendar on that day, once per episode,
    only by a bridge that may write (--apply); never deleted by the bridge.
    BRIDGE_INTERVALS_NOTES=false turns it off. And an e-mail or push message, when
    set up (alerts.py).
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date
from typing import Any, NamedTuple

import requests

from . import __version__, alerts
from .config import effective_source, key_fingerprint

log = logging.getLogger(__name__)

PYPI_URL = "https://pypi.org/pypi/garmin-intervals-bridge/json"
# A release is on PyPI a while before its image (the 0.14.0 image came an hour later): a container hears
# of a release once the image is out. Docker Hub and ghcr.io get it in one push.
IMAGE_TAG_URL = "https://hub.docker.com/v2/repositories/futurewebat/garmin-intervals-bridge/tags/{}"
RELEASE_URL = "https://github.com/futureweb/garmin-intervals-bridge/releases/tag/v{}"
SKIPPED_KEY = "update:skipped"               # the release its owner skipped: no hint until a newer one
CONTAINER_HOW = ("pull the new image and recreate the container (Compose: docker compose pull, then docker "
                 "compose up -d; Unraid: Docker, Check for Updates, apply update; Synology: the project's "
                 "Action, Stop, then Build)")
LOGIN_NOTE_KEY = "notice:garmin_login"
WAITING_KEY = "notice:garmin_sign_in_due"    # Garmin wants a new sign-in: set until it answers again
# Set by the web page after a Garmin sign-in: a `run` waiting for one goes on at once.
SIGNED_IN = threading.Event()
LOGIN_NOTE_NAME = "Garmin bridge: Garmin login needed"
LOGIN_NOTE_TEXT = ("The garmin-intervals-bridge can no longer sign in to Garmin Connect: the saved session "
                   "expired or was revoked. Nothing is synced until you sign in again: on the bridge's web page "
                   "('garmin-intervals-bridge ui', then Garmin) or with 'garmin-intervals-bridge login' on the "
                   "computer the bridge runs on. The bridge does not delete this note; remove it whenever you "
                   "like.")


def _version(text: str) -> tuple[int, ...] | None:
    """'0.8.1' -> (0, 8, 1); pre-releases and anything else -> None (never offered)."""
    return tuple(int(p) for p in text.split(".")) if re.fullmatch(r"\d+(\.\d+){1,3}", text or "") else None


class Release(NamedTuple):
    """What pypi.org says about this version. `latest`: the release to go to – the newest final one
    PyPI did not withdraw, when newer than this one (or older, when this one was withdrawn);
    `withdrawn`: PyPI withdrew (yanked) this version – the reason, "" without one – else None;
    `waiting`: a newer release whose container image is not out yet (asked again sooner)."""
    latest: str | None = None
    withdrawn: str | None = None
    waiting: str | None = None


def _finals(data: dict) -> dict[str, str | None]:
    """Every final release on PyPI -> None, or the reason it was withdrawn ("" without one)."""
    releases = data.get("releases")
    if not isinstance(releases, dict):           # only the newest is said: take that one
        info = data["info"]
        if _version(str(info["version"])) is None:
            return {}
        return {str(info["version"]): (info.get("yanked_reason") or "") if info.get("yanked") else None}
    finals: dict[str, str | None] = {}
    for text, files in releases.items():
        if _version(text) is None or not files:
            continue
        gone = all(f.get("yanked") for f in files)
        finals[text] = next((str(f["yanked_reason"]) for f in files if f.get("yanked_reason")), "") if gone else None
    return finals


def _image_out(version: str, http: Any, timeout: float) -> bool:
    """Docker Hub has the image of `version`; only its plain "no such tag" says no – when Docker Hub
    does not answer, a hint too early beats none at all."""
    try:
        return http.get(IMAGE_TAG_URL.format(version), timeout=timeout).status_code != 404
    except Exception:
        return True


def check(current: str | None = None, *, in_container: bool = False, session: Any = None,
          timeout: float = 10) -> Release | None:
    """pypi.org's answer for this version; None when it does not answer, and for a pre-release of the
    bridge itself (a beta from GitHub): its testers hear of the release where they got the beta."""
    mine_text = current or __version__
    mine = _version(mine_text)
    if mine is None:
        return None
    http = session or requests
    try:
        response = http.get(PYPI_URL, timeout=timeout)
        response.raise_for_status()
        finals = _finals(response.json())
    except Exception as exc:
        log.debug("Update check failed: %s", type(exc).__name__)
        return None
    newest = max((v for v, gone in finals.items() if gone is None), key=_version, default=None)
    withdrawn = finals.get(mine_text)
    if newest is None or newest == mine_text or (withdrawn is None and _version(newest) < mine):
        return Release(withdrawn=withdrawn)
    if _version(newest) > mine and in_container and not _image_out(newest, http, timeout):
        return Release(withdrawn=withdrawn, waiting=newest)
    return Release(latest=newest, withdrawn=withdrawn)


def skipped(store: Any) -> str | None:
    return store.get_meta(SKIPPED_KEY) or None


def skip(store: Any, version: str) -> None:
    store.set_meta(SKIPPED_KEY, version)


def unskip(store: Any) -> None:
    store.set_meta(SKIPPED_KEY, "")


def told(release: Release | None, skipped_version: str | None) -> str | None:
    """The release to tell of: not one its owner skipped (nor an older one); the way out of a
    withdrawn version always."""
    if release is None or release.latest is None:
        return None
    if release.withdrawn is None and skipped_version:
        mark = _version(skipped_version)
        if mark is not None and mark >= _version(release.latest):
            return None
    return release.latest


def update_how(*, in_container: bool, pin: str | None = None, pip: str = "python -m pip",
               bridge: str = "garmin-intervals-bridge") -> str:
    """The way to update, in words; `pin`: back to that older release (this one was withdrawn)."""
    if in_container:
        return (f"use the image tag {pin} instead of latest and recreate the container" if pin
                else CONTAINER_HOW)
    what = f"garmin-intervals-bridge=={pin}" if pin else "--upgrade garmin-intervals-bridge"
    return (f"{pip} install {what}, then restart it (log out and in, or: {bridge} autostart), "
            "and an open web page too")


def pin_for(target: str) -> str | None:
    """The release to name exactly: an older one (back from a withdrawn version); None for a newer one."""
    mine = _version(__version__)
    return target if mine is not None and _version(target) < mine else None


def update_finding(settings: Any, *, in_container: bool, store: Any = None, session: Any = None) -> dict | None:
    if not getattr(settings, "update_check", False):
        return None
    release = check(in_container=in_container, session=session)
    if release is None:
        return None
    target = told(release, skipped(store) if store is not None else None)
    if release.withdrawn is not None:
        why = f" ({release.withdrawn})" if release.withdrawn else ""
        if target is None:
            then = (f"the image of {release.waiting}, which replaces it, is not out yet" if release.waiting
                    else "no other release to go to yet")
        else:
            pin = pin_for(target)
            then = (f"go back to {target}: " if pin else
                    f"go to {target} (what's new: {RELEASE_URL.format(target)}): ") + update_how(
                        in_container=in_container, pin=pin)
        return {"alert": False, "what": f"this version was withdrawn: {__version__}",
                "detail": f"pypi.org withdrew {__version__}{why}; {then}"}
    if target is None:
        return None
    return {"alert": False, "what": f"update available: {target}",
            "detail": f"this is {__version__}; what's new: {RELEASE_URL.format(target)}; to update: "
                      f"{update_how(in_container=in_container)}; to hear no more of {target}: "
                      "garmin-intervals-bridge update --skip"}


def login_needed(settings: Any, store: Any, intervals: Any, today: date, *, apply: bool) -> bool:
    """Tell the owner once per episode: an e-mail / push message (when set up), and the note in
    the calendar (a bridge that may write); True when the note was written."""
    if not store.get_meta(WAITING_KEY):
        store.set_meta(WAITING_KEY, str(today or "yes"))
    alerts.login_needed(settings, store)
    if not apply or not getattr(settings, "intervals_notes", False) or intervals is None:
        return False
    if store.get_meta(LOGIN_NOTE_KEY):
        return False                                      # this episode is in the calendar already
    try:
        intervals.create_note(today, LOGIN_NOTE_NAME, LOGIN_NOTE_TEXT if effective_source(settings)
                              != "hybrid" else LOGIN_NOTE_TEXT.replace("Nothing is synced until you sign in again:",
                              "Personal API work continues. Direct-only data waits until you sign in again:"))
    except Exception as exc:
        log.warning("Could not put the 'Garmin login needed' note in the Intervals calendar: %s",
                    type(exc).__name__)
        return False
    store.set_meta(LOGIN_NOTE_KEY, today.isoformat())
    log.info("Put a 'Garmin login needed' note in the Intervals calendar on %s", today)
    return True


def garmin_ok(store: Any) -> None:
    """Garmin answered: the episode is over, the next expiry gets its own note."""
    if time.time() - (store.meta_updated("garmin_last_ok") or 0) >= 60:
        store.set_meta("garmin_last_ok")
    for key in (LOGIN_NOTE_KEY, alerts.LOGIN_KEY, WAITING_KEY):
        if store.get_meta(key):
            store.set_meta(key, "")


PERSONAL_WAITING_KEY = "notice:personal_key_due"
PERSONAL_NOTE_KEY = "notice:personal_key"
PERSONAL_ALERT_KEY = "alert:personal_key"
PERSONAL_TEXT = ("Personal API key needs replacement. Set a new GARMIN_PERSONAL_API_KEY in the bridge settings, "
                 "or select direct mode. Garmin may have expired or revoked the key.")


def personal_key_needed(settings: Any, store: Any, intervals: Any, today: date, *, apply: bool = False,
                        malformed: bool = False) -> None:
    """Report a rejected or missing key once per episode, separately from direct login."""
    text = ("Personal API key is malformed or empty. Check GARMIN_PERSONAL_API_KEY in the bridge settings."
            if malformed else PERSONAL_TEXT)
    if effective_source(settings) == "hybrid":
        text += (" Direct login also needs attention; sign in to resume shared data."
                 if store.get_meta(WAITING_KEY) else " Direct login serves shared data when available.")
    if not store.get_meta(PERSONAL_WAITING_KEY):
        store.set_meta(PERSONAL_WAITING_KEY, today.isoformat())
        log.warning(text)
    if alerts.channels(settings) and not store.get_meta(PERSONAL_ALERT_KEY):
        store.set_meta(PERSONAL_ALERT_KEY, "attempted")
        result = alerts.send(settings, "Garmin bridge: Personal API key needs replacement", text)
        if "sent" in result.values():
            store.set_meta(PERSONAL_ALERT_KEY, "sent")
    if apply and getattr(settings, "intervals_notes", False) and intervals is not None and not store.get_meta(
            PERSONAL_NOTE_KEY):
        try:
            store.set_meta(PERSONAL_NOTE_KEY, "attempted")
            intervals.create_note(today, "Garmin bridge: Personal API key needs replacement", text)
            store.set_meta(PERSONAL_NOTE_KEY, today.isoformat())
        except Exception:
            log.warning("Could not put the Personal API key notice in the calendar")


def personal_ok(store: Any) -> None:
    """A successful Personal data request clears only Personal credential notices."""
    from .personal import AUTH_WAIT_KEY
    if time.time() - (store.meta_updated("personal_last_ok") or 0) >= 60:
        store.set_meta("personal_last_ok")
    for key in (PERSONAL_WAITING_KEY, PERSONAL_NOTE_KEY, PERSONAL_ALERT_KEY, AUTH_WAIT_KEY):
        if store.get_meta(key):
            store.set_meta(key, "")


def personal_authorization_needed(settings: Any, store: Any) -> None:
    """A fresh token still gets 401: one visible incident, no repeated token issuance."""
    from .personal import AUTH_WAIT_KEY
    if not store.get_meta(AUTH_WAIT_KEY):
        text = ("Personal API authorization failed after token renewal (HTTP 401). "
                "The affected endpoint waits six hours; a second endpoint or settings failure pauses all Personal "
                "requests. Validate the key in settings, "
                "run personal-check or replace it to retry sooner.")
        log.warning(text)
        if alerts.channels(settings):
            alerts.send(settings, "Garmin bridge: Personal API authorization failed", text)
        store.set_meta(AUTH_WAIT_KEY, "waiting")


def personal_expiry_reminders(settings: Any, store: Any, intervals: Any, today: date, *,
                               apply: bool = False, short: bool = False) -> None:
    """Reminders once per key/date/threshold; calendar notes wait for an applying run."""
    key = getattr(settings, "garmin_personal_api_key", "")
    expiry = getattr(settings, "garmin_personal_expires", None)
    if not key or (expiry and today > expiry):
        return
    fingerprint = key_fingerprint(key)[:16]
    identity = f"{fingerprint}:{expiry or 'unknown'}"
    days = (expiry - today).days if expiry else None
    thresholds = [n for n in (14, 3) if days is not None and 0 <= days <= n]
    if short and not store.get_meta(f"personal:short:{identity}"):
        store.set_meta(f"personal:short:{identity}", "yes")
    if store.get_meta(f"personal:short:{identity}"):
        thresholds.append(1)
    for threshold in ([min(thresholds)] if thresholds else []):
        prefix = f"notice:personal_expiry:{identity}:{threshold}"
        text = ("Personal API key expires within a day (the freshly issued token has a short lifetime)."
                if threshold == 1 else f"Personal API key expires on {expiry} ({days} days left).")
        text += " Replace it in Garmin Connect and update the bridge settings."
        title = "Garmin bridge: Personal API key expiry reminder"
        if not store.get_meta(prefix + ":logged"):
            log.warning(text)
            store.set_meta(prefix + ":logged", "yes")
        if alerts.channels(settings) and not store.get_meta(prefix + ":alert"):
            store.set_meta(prefix + ":alert", "attempted")
            result = alerts.send(settings, title, text)
            if "sent" in result.values():
                store.set_meta(prefix + ":alert", "sent")
        if (apply and getattr(settings, "intervals_notes", False) and intervals is not None
                and not store.get_meta(prefix + ":note")):
            try:
                intervals.create_note(today, title, text)
                store.set_meta(prefix + ":note", "sent")
            except Exception:
                log.warning("Could not put the Personal API expiry reminder in the calendar")
