"""Public appearance and administrator-only, revision-checked changes."""
import hashlib
import base64
import json
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy.orm import Session

from core.branding import MAX_IMAGE_BYTES, sanitize_image
from core.branding_limits import MAX_IMAGE_PIXELS, MAX_BACKGROUND_BYTES, MAX_LOGO_BYTES
from core.financial_access import locked_financial_context
from core.provisioning import security_event
from core.security import require_permission
from database import get_db
from models.branding import BrandingConfiguration

router = APIRouter(tags=["Erscheinungsbild"])
admin = require_permission("system.manage")


def appearance(row):
    digest = row.background_hash if row else None
    lines = organization_lines(row)
    return {"revision": row.revision if row else 1,
            "drk_branding": row.drk_branding if row else False,
            "custom_background": bool(digest),
            "background_url": f"/api/v1/branding/background/{digest}" if digest else "/branding/login-default.png",
            "organization_name": " ".join(line for line in lines.values() if line),
            **lines,
            "show_organization_name": row.show_organization_name if row else True,
            "accent_color": row.accent_color if row else "#e60005",
            "login_theme": row.login_theme if row else "dark",
            "login_tint": row.login_tint if row else False,
            "logo_light_url": logo_url(row, "light"), "logo_dark_url": logo_url(row, "dark"),
            "limits": {"upload_bytes": MAX_IMAGE_BYTES, "upload_pixels": MAX_IMAGE_PIXELS,
                       "background_bytes": MAX_BACKGROUND_BYTES, "background_edge": 2560,
                       "background_pixels": 3686400, "logo_bytes": MAX_LOGO_BYTES,
                       "logo_width": 1024, "logo_height": 512}}


def organization_lines(row):
    return {f"organization_line_{number}": (getattr(row, f"organization_line_{number}", "") or "")
            for number in (1, 2, 3)}


def logo_url(row, mode):
    digest = getattr(row, "logo_" + mode + "_hash", None)
    return f"/api/v1/branding/logo/{mode}/{digest}" if digest else None


@router.get("/branding/logo/{mode}/{digest}")
def logo(mode: Literal["light", "dark"], digest: str, db: Session = Depends(get_db)):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise HTTPException(404, "Logo nicht gefunden.")
    row = db.query(BrandingConfiguration).filter(BrandingConfiguration.id == 1,
        getattr(BrandingConfiguration, "logo_" + mode + "_hash") == digest).first()
    content = getattr(row, "logo_" + mode, None)
    if not content:
        raise HTTPException(404, "Logo nicht gefunden.")
    return Response(bytes(content), media_type="image/webp", headers={"X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'inline; filename="logo-{mode}.webp"'})


def locked_settings(db, request, revision):
    _, _, actor = locked_financial_context(db, request, "system.manage")
    row = db.query(BrandingConfiguration).filter_by(id=1).populate_existing().with_for_update().first()
    if row is None:
        row = BrandingConfiguration(id=1, revision=1, drk_branding=False)
        db.add(row)
    if row.revision != revision:
        raise HTTPException(409, "Das Erscheinungsbild wurde inzwischen geändert. Bitte neu laden.")
    return row, actor


@router.get("/branding")
def public_settings(db: Session = Depends(get_db)):
    # No identity provider, mailbox, issuer or other private configuration here.
    return appearance(db.get(BrandingConfiguration, 1))


@router.get("/branding/background/{digest}")
def background(digest: str, db: Session = Depends(get_db)):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise HTTPException(404, "Hintergrundbild nicht gefunden.")
    row = db.query(BrandingConfiguration).filter_by(id=1, background_hash=digest).first()
    if row is None or not row.background:
        raise HTTPException(404, "Hintergrundbild nicht gefunden.")
    return Response(bytes(row.background), media_type="image/webp",
                    headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": 'inline; filename="login-background.webp"'})


@router.get("/admin/branding")
def read(db: Session = Depends(get_db), claims: dict = Depends(admin)):
    return appearance(db.get(BrandingConfiguration, 1))


def keycloak_theme_css(theme, tinted):
    palettes = {
        "light": "color-scheme:light;--drk-text:#25303b;--drk-muted:#46576d;--drk-surface:#fff;--drk-panel:#ffffffd4;--drk-border:#9caec4;--drk-link:#164d7d;--drk-danger:#a12335;--drk-theme-overlay:linear-gradient(#eff4f6b8,#e9f0f3c9);--drk-logo-image:url('../img/drk-light.png');",
        "dark": "color-scheme:dark;--drk-text:#e4eaf3;--drk-muted:#b5c1d3;--drk-surface:#182231;--drk-panel:#102237d9;--drk-border:#65758d;--drk-link:#abd5ff;--drk-danger:#ffb1bd;--drk-theme-overlay:linear-gradient(#071021cc,#071021e0);--drk-logo-image:url('../img/drk-dark.png');",
    }
    css = ":root {" + palettes["light" if theme == "system" else theme] + "}\n"
    if theme == "system":
        css += "@media(prefers-color-scheme:dark) { :root {" + palettes["dark"] + "} }\n"
    if tinted:
        css += ":root { --drk-overlay:var(--drk-theme-overlay); }\n"
    return css


@router.get("/admin/branding/keycloak.css")
def keycloak_appearance(db: Session = Depends(get_db), claims: dict = Depends(admin)):
    """A deployable snapshot: fixed CSS and sanitized raster bytes, no arbitrary URLs/code."""
    row = db.get(BrandingConfiguration, 1)
    css = "/* Rechnungsverwaltung: Keycloak appearance snapshot. No credentials. */\n"
    theme = row.login_theme if row else "dark"
    css += keycloak_theme_css(theme, row.login_tint if row else False)
    if row:
        color = row.accent_color
        channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
        luminance = sum(c * w for c, w in zip(linear, (.2126, .7152, .0722)))
        foreground = "#000000" if luminance > .179 else "#ffffff"
        toward = 255 if foreground == "#000000" else 0
        hover = "#" + "".join(f"{round(c * 255 + (toward - c * 255) * .16):02x}" for c in channels)
        css += f":root {{ --drk-accent:{color}; --drk-on-accent:{foreground}; --drk-accent-hover:{hover}; }}\n"
        name = " ".join(line for line in organization_lines(row).values() if line)
        if row.show_organization_name and name:
            css += ".drk-organization::after { content:" + json.dumps(name, ensure_ascii=False) + "; }\n"
        if not row.drk_branding:
            if not row.logo_light and not row.logo_dark:
                css += ".drk-logo { display:none!important; }\n"
            else:
                css += ".drk-logo { display:block; }\n"
                for mode in ("light", "dark"):
                    content = getattr(row, "logo_" + mode)
                    fallback = False
                    if not content:
                        content = row.logo_light or row.logo_dark
                        fallback = True
                    uri = "data:image/webp;base64," + base64.b64encode(bytes(content)).decode("ascii")
                    background = ("#fff" if row.logo_light else "#16272f") if fallback else "transparent"
                    rule = f".drk-logo img {{ content:url('{uri}'); }} .drk-logo {{ background:{background}; }}"
                    if theme == mode or theme == "system" and mode == "light":
                        css += rule + "\n"
                    elif theme == "system":
                        css += f"@media(prefers-color-scheme:dark) {{ {rule} }}\n"
    if row and row.background:
        image = "data:image/webp;base64," + base64.b64encode(bytes(row.background)).decode("ascii")
        css += "body#keycloak-bg { background-image:var(--drk-overlay),url('" + image + "'); }\n"
        css += ".drk-backdrop img { content:url('" + image + "'); }\n"
    css += "@media(forced-colors:active) { body#keycloak-bg { background-image:none; } }\n"
    return Response(css, media_type="text/css", headers={
        "Content-Disposition": 'attachment; filename="appearance.css"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


class BrandingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    drk_branding: StrictBool
    organization_name: str = Field(default="", max_length=100)
    organization_line_1: str = Field(default="", max_length=100)
    organization_line_2: str = Field(default="", max_length=100)
    organization_line_3: str = Field(default="", max_length=100)
    show_organization_name: StrictBool = True
    accent_color: str = Field(default="#e60005", pattern=r"^#[0-9a-fA-F]{6}$")
    login_theme: Literal["dark", "light", "system"] = "dark"
    login_tint: StrictBool = False

    @field_validator("organization_name", "organization_line_1", "organization_line_2", "organization_line_3")
    @classmethod
    def clean_name(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 or c in "\u2028\u2029" for c in value):
            raise ValueError("Der Organisationsname darf keine Steuerzeichen enthalten.")
        return value.strip()


@router.put("/admin/branding")
def update(value: BrandingUpdate, request: Request, db: Session = Depends(get_db), claims: dict = Depends(admin)):
    row, actor = locked_settings(db, request, value.revision)
    before = row.drk_branding
    row.drk_branding = value.drk_branding
    # Existing clients updating the DRK toggle must preserve newer preferences.
    for field in ("organization_line_1", "organization_line_2", "organization_line_3", "show_organization_name", "accent_color", "login_theme", "login_tint"):
        if field in value.model_fields_set:
            setattr(row, field, getattr(value, field).lower() if field == "accent_color" else getattr(value, field))
    # Retain the old one-line API for older clients, while new clients own explicit lines.
    if "organization_name" in value.model_fields_set and not any(
            f"organization_line_{number}" in value.model_fields_set for number in (1, 2, 3)):
        row.organization_line_1 = value.organization_name
        row.organization_line_2 = row.organization_line_3 = ""
    row.revision += 1
    security_event(db, "branding.updated", actor_id=actor,
                   details={"before": before, "drk_branding": row.drk_branding, "revision": row.revision})
    db.commit()
    return appearance(row)


@router.post("/admin/branding/background")
def upload(request: Request, revision: int = Query(ge=1), file: UploadFile = File(...),
           db: Session = Depends(get_db), claims: dict = Depends(admin)):
    # FastAPI runs this synchronous handler in a worker thread. Decode before
    # taking locks, then recheck the session/role and revision before writing.
    try:
        optimized = sanitize_image(file.file.read(MAX_IMAGE_BYTES + 1))
        content = optimized["content"]
    finally:
        file.file.close()
    row, actor = locked_settings(db, request, revision)
    row.background = content
    row.background_hash = hashlib.sha256(content).hexdigest()
    row.revision += 1
    security_event(db, "branding.background_updated", actor_id=actor,
                   details={"sha256": row.background_hash, "revision": row.revision})
    db.commit()
    return {**appearance(row), "processed_image": optimized["info"]}


@router.delete("/admin/branding/background")
def reset(request: Request, revision: int = Query(ge=1),
          db: Session = Depends(get_db), claims: dict = Depends(admin)):
    row, actor = locked_settings(db, request, revision)
    row.background = None
    row.background_hash = None
    row.revision += 1
    security_event(db, "branding.background_reset", actor_id=actor, details={"revision": row.revision})
    db.commit()
    return appearance(row)


@router.post("/admin/branding/logo/{mode}")
def upload_logo(mode: Literal["light", "dark"], request: Request, revision: int = Query(ge=1),
                file: UploadFile = File(...), db: Session = Depends(get_db), claims: dict = Depends(admin)):
    try:
        optimized = sanitize_image(file.file.read(MAX_IMAGE_BYTES + 1), "logo")
    finally:
        file.file.close()
    row, actor = locked_settings(db, request, revision)
    content = optimized["content"]
    digest = hashlib.sha256(content).hexdigest()
    setattr(row, "logo_" + mode, content)
    setattr(row, "logo_" + mode + "_hash", digest)
    row.revision += 1
    security_event(db, "branding.logo_updated", actor_id=actor,
                   details={"mode": mode, "sha256": digest, "revision": row.revision})
    db.commit()
    return {**appearance(row), "processed_image": optimized["info"]}


@router.delete("/admin/branding/logo/{mode}")
def reset_logo(mode: Literal["light", "dark"], request: Request, revision: int = Query(ge=1),
               db: Session = Depends(get_db), claims: dict = Depends(admin)):
    row, actor = locked_settings(db, request, revision)
    setattr(row, "logo_" + mode, None)
    setattr(row, "logo_" + mode + "_hash", None)
    row.revision += 1
    security_event(db, "branding.logo_reset", actor_id=actor, details={"mode": mode, "revision": row.revision})
    db.commit()
    return appearance(row)
