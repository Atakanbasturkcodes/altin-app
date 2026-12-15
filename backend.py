# -*- coding: utf-8 -*-
"""One-shot Harem Altin Socket.IO -> HTTP JSON bridge for the Gold App."""

import math
import threading
from typing import Any
import logging
import websocket

logging.basicConfig(level=logging.DEBUG)
websocket.enableTrace(True)

import socketio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware


HAREM_SOCKET_URL = "https://hrmsocketonly.haremaltin.com"
SOCKET_TIMEOUT_SECONDS = 15

# Only the GitHub Pages origin hosting the existing frontend is allowed.
FRONTEND_ORIGIN = "https://atakanbasturkcodes.github.io"

app = FastAPI(title="Altin App Price Backend", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

# Prevent two rapid YENILE clicks from opening simultaneous upstream sockets.
_fetch_lock = threading.Lock()


def _to_positive_float(container: dict[str, Any], key: str) -> float:
    raw = container.get(key)
    if raw is None or raw == "":
        raise ValueError(f"Fiyat alanı eksik: {key}")
    value = float(str(raw).replace(",", "."))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Geçersiz fiyat: {key}={raw!r}")
    return value


def _fetch_one_snapshot() -> dict[str, int | float]:
    """Connect once, accept the first complete valid price_changed packet, disconnect."""
    received = threading.Event()
    result: dict[str, Any] = {}
    callback_error: dict[str, str] = {}

    client = socketio.Client(
        reconnection=False,
        logger=True,
        engineio_logger=True,
    )

    @client.on("price_changed")
    def on_price_changed(message: dict[str, Any]) -> None:
        # Ignore any later packets after the first accepted snapshot.
        if received.is_set():
            return
        try:
            data = message.get("data", {}) if isinstance(message, dict) else {}
            if not isinstance(data, dict):
                raise ValueError("price_changed paketi içinde 'data' nesnesi bulunamadı.")

            quarter = _to_positive_float(data.get("CEYREK_ESKI", {}), "alis")
            half = _to_positive_float(data.get("YARIM_ESKI", {}), "alis")
            full = _to_positive_float(data.get("TEK_ESKI", {}), "alis")
            ata = _to_positive_float(data.get("ATA_ESKI", {}), "alis")
            gram = _to_positive_float(data.get("KULCEALTIN", {}), "alis")

            result.update(
                {
                    "CEYREK": int(round(quarter)),
                    "YARIM": int(round(half)),
                    "TAM": int(round(full)),
                    "ATA": int(round(ata)),
                    "GRAM": gram,
                }
            )
            received.set()
        except Exception as exc:
            # A partial/empty packet is not treated as a valid snapshot.
            callback_error["message"] = str(exc)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }

    try:
        client.connect(
            HAREM_SOCKET_URL,
            transports=["websocket"],
            headers=headers,
            wait_timeout=SOCKET_TIMEOUT_SECONDS,
        )

        if not received.wait(timeout=SOCKET_TIMEOUT_SECONDS):
            detail = callback_error.get("message")
            if detail:
                raise TimeoutError(
                    "Socket bağlantısı kuruldu ancak geçerli fiyat paketi alınamadı. "
                    f"Son paket açıklaması: {detail}"
                )
            raise TimeoutError(
                f"Socket bağlantısı kuruldu ancak {SOCKET_TIMEOUT_SECONDS} saniye içinde "
                "price_changed verisi gelmedi."
            )

        return dict(result)

    finally:
        try:
            if client.connected:
                client.disconnect()
        except Exception:
            pass


@app.get("/")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "altin-price-backend"}


@app.get("/api/prices")
def prices() -> dict[str, Any]:
    if not _fetch_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Önceki fiyat isteği henüz tamamlanmadı. Birkaç saniye sonra tekrar deneyin.",
        )

    try:
        try:
            snapshot = _fetch_one_snapshot()
            return {"ok": True, "data": snapshot}
        except Exception as exc:
            # Keep the reason visible in the frontend error label for diagnosis.
            raise HTTPException(
                status_code=502,
                detail=f"Harem Altın Socket.IO bağlantısı/veri alma hatası: {type(exc).__name__}: {exc}",
            ) from exc
    finally:
        _fetch_lock.release()
