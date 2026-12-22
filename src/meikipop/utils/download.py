# meikipop/utils/download.py
"""Downloads one file safely: resumable, cancellable and checked against a known checksum."""
import hashlib
import logging
import os

import requests

logger = logging.getLogger(__name__)

ATTEMPTS = 3
RETRY_WAIT = 2  # seconds


class DownloadCancelled(Exception):
    pass


class DownloadDamaged(RuntimeError):
    """The file isn't the expected one. It was deleted without being used."""


def download_file(url, sha256, dest, progress, cancel):
    """Save `url` as `dest`. The file only gets its final name once the checksum matches.

    progress(percent) is called with whole numbers. `cancel` is a threading.Event: setting it stops
    the download. Unfinished data stays in `dest`.part, so the next try continues from there.
    """
    part = dest + ".part"
    logger.info(f"Downloading {url}")
    for attempt in range(1, ATTEMPTS + 1):
        try:
            _fetch(url, part, progress, cancel)
            break
        except requests.RequestException as e:
            logger.warning(f"Download attempt {attempt} of {ATTEMPTS} failed: {e}")
            if attempt == ATTEMPTS:
                raise RuntimeError("the download was interrupted") from e
            if cancel.wait(RETRY_WAIT):
                raise DownloadCancelled() from e

    digest = hashlib.sha256()
    with open(part, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        os.remove(part)
        raise DownloadDamaged("the downloaded file was damaged")
    os.replace(part, dest)


def _fetch(url, part, progress, cancel):
    have = os.path.getsize(part) if os.path.exists(part) else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    with requests.get(url, stream=True, timeout=30, headers=headers) as r:
        if r.status_code == 416:  # the partial file is already complete
            return
        r.raise_for_status()
        if r.status_code != 206:  # the server ignored the range and sends everything again
            have = 0
        total = have + int(r.headers.get("content-length", 0))
        shown = None
        with open(part, "ab" if have else "wb") as f:
            for chunk in r.iter_content(1 << 18):
                if cancel.is_set():
                    raise DownloadCancelled()
                f.write(chunk)
                have += len(chunk)
                percent = min(99, have * 100 // total) if total else 0
                if percent != shown:
                    shown = percent
                    progress(percent)
    if have < total:
        raise requests.ConnectionError("the connection closed early")
