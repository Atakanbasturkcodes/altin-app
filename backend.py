# -*- coding: utf-8 -*-
"""Harem Altin price bridge: HEMENDOVIZ public snapshot -> HTTP JSON."""

import json
import math
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware


# HEMENDOVIZ exposes the live Harem Altin snapshot used by its Harem page.
# The browser frontend calls this backend; this backend calls HEMENDOVIZ server-to-server.
HEMENDOVIZ_LATEST_URL = "https://hemendoviz.com/harem/latest"
HTTP_TIMEOUT_SECONDS = 15
FRONTEND_ORIGIN = "https://atakanbasturkcodes.github.io"

app = FastAPI(title="Altin App Price Backend", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

_fetch_lock = threading.Lock()


def _positive_number(item: Any, code: str) -> float:
    if not isinstance(item, dict):
        raise ValueError(f"Kaynak veride {code} nesnesi bulunamadi.")

    raw = item.get("alis")
    if raw is None or raw == "":
        raise ValueError(f"Kaynak veride {code}.alis alani eksik.")

    value = float(str(raw).replace(",", "."))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Kaynak veride gecersiz fiyat: {code}.alis={raw!r}")
    return value


def _fetch_one_snapshot() -> tuple[dict[str, int | float], str | None]:
    # A changing query parameter prevents an intermediary from reusing an old snapshot.
    url = f"{HEMENDOVIZ_LATEST_URL}?t={int(time.time() * 1000)}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Referer": "https://hemendoviz.com/harem",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        },
        method="GET",
    )

    with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
        status = getattr(response, "status", 200)
        if status != 200:
            raise RuntimeError(f"HEMENDOVIZ HTTP yaniti: {status}")
        raw_body = response.read()

    payload = json.loads(raw_body.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise ValueError("HEMENDOVIZ yaniti beklenen JSON biciminde degil veya ok=false.")

    source_data = payload.get("data")
    if not isinstance(source_data, dict):
        raise ValueError("HEMENDOVIZ yanitinda data nesnesi bulunamadi.")

    quarter = _positive_number(source_data.get("CEYREK_ESKI"), "CEYREK_ESKI")
    half = _positive_number(source_data.get("YARIM_ESKI"), "YARIM_ESKI")
    full = _positive_number(source_data.get("TEK_ESKI"), "TEK_ESKI")
    ata = _positive_number(source_data.get("ATA_ESKI"), "ATA_ESKI")
    gram = _positive_number(source_data.get("KULCEALTIN"), "KULCEALTIN")

    snapshot: dict[str, int | float] = {
        "CEYREK": int(round(quarter)),
        "YARIM": int(round(half)),
        "TAM": int(round(full)),
        "ATA": int(round(ata)),
        "GRAM": gram,
    }
    updated_at = payload.get("updatedAt")
    return snapshot, str(updated_at) if updated_at else None


@app.get("/")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "altin-price-backend"}


@app.get("/api/prices")
def prices() -> dict[str, Any]:
    if not _fetch_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Onceki fiyat istegi henuz tamamlanmadi. Birkaç saniye sonra tekrar deneyin.",
        )

    try:
        try:
            snapshot, source_updated_at = _fetch_one_snapshot()
            return {
                "ok": True,
                "data": snapshot,
                "source": "Harem Altin (HEMENDOVIZ aktarimi)",
                "sourceUpdatedAt": source_updated_at,
            }
        except HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"HEMENDOVIZ HTTP hatasi: {exc.code} {exc.reason}",
            ) from exc
        except URLError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"HEMENDOVIZ baglanti hatasi: {exc.reason}",
            ) from exc
        except TimeoutError as exc:
            raise HTTPException(
                status_code=504,
                detail=f"HEMENDOVIZ zaman asimi: {exc}",
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"HEMENDOVIZ veri alma hatasi: {type(exc).__name__}: {exc}",
            ) from exc
    finally:
        _fetch_lock.release()
