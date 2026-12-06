"""Google Cloud credentials. Uses Application Default Credentials (Cloud Run service
account, or `gcloud auth application-default login`). For local dev without ADC it
falls back to the signed-in gcloud user, refreshing the access token as it expires."""
from __future__ import annotations

import datetime as dt
import logging
import subprocess
from functools import lru_cache

import google.auth
from google.auth import credentials as ga_credentials

log = logging.getLogger("stockbridge.gcp")


class GcloudUserCredentials(ga_credentials.Credentials):
    def refresh(self, request) -> None:
        self.token = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True, timeout=20).strip()
        # google-auth compares against naive UTC
        self.expiry = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(minutes=45)

    @property
    def requires_scopes(self) -> bool:
        return False


@lru_cache(maxsize=1)
def credentials():
    """Return credentials for Google clients, or None to let them resolve ADC themselves."""
    try:
        google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        return None
    except Exception:
        pass
    try:
        c = GcloudUserCredentials()
        c.refresh(None)
        log.info("no ADC found; using the signed-in gcloud user")
        return c
    except Exception as e:
        log.warning("no Google credentials: %s", e)
        return None
