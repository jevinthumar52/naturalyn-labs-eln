"""System info and LAN Wi-Fi discovery endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app import config
from app.services.network import get_all_lan_urls, get_lan_ipv4, is_local_request

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/info")
def system_info(request: Request) -> dict:
    """Return app metadata, host Wi-Fi URLs, and whether caller is the host PC."""
    lan_ip = get_lan_ipv4()
    urls = get_all_lan_urls(config.PORT)
    return {
        "app_name": config.APP_NAME,
        "brand_name": config.APP_BRAND,
        "tagline": config.APP_TAGLINE,
        "version": config.APP_VERSION,
        "port": config.PORT,
        "lan_ip": lan_ip,
        "primary_url": urls[0],
        "lan_urls": urls,
        "is_host_client": is_local_request(request),
    }
