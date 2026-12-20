"""Load config.yaml (credentials may come from the environment instead)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml


class ConfigError(ValueError):
    pass


def load_config(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"{p} not found: copy config.example.yaml to {p.name} and fill it in")
    with p.open() as fh:
        cfg = yaml.safe_load(fh) or {}
    ccb = cfg.setdefault("ccb", {}) or {}
    ccb["username"] = os.environ.get("CCB_API_USERNAME") or ccb.get("username", "")
    ccb["password"] = os.environ.get("CCB_API_PASSWORD") or ccb.get("password", "")
    ccb["subdomain"] = os.environ.get("CCB_SUBDOMAIN") or ccb.get("subdomain", "")
    # API v2 (OAuth): client credentials Pushpay issued, and where tokens are kept.
    ccb["client_id"] = os.environ.get("CCB_CLIENT_ID") or ccb.get("client_id", "")
    ccb["client_secret"] = os.environ.get("CCB_CLIENT_SECRET") or ccb.get("client_secret", "")
    ccb.setdefault("api_version", 1)
    ccb.setdefault("redirect_uri", "http://localhost:8765/oauth/callback")
    tok = Path(ccb.get("token_file") or "data/ccb_token.json")
    ccb["token_file"] = str(tok if tok.is_absolute() else (p.parent / tok))
    cfg["ccb"] = ccb
    cfg.setdefault("target", 0.40)
    cfg.setdefault("database", "data/volunteers.db")
    # Resolve the database path relative to the config file.
    db = Path(cfg["database"])
    cfg["database"] = str(db if db.is_absolute() else (p.parent / db))
    return cfg
