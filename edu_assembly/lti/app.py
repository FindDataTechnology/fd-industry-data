"""LTI 1.3 薄服务：OIDC login → launch / deep linking（FastAPI）。

与 MCP 服务同镜像不同启动命令；环境变量：
  LTI_ISSUER LTI_CLIENT_ID LTI_DEPLOYMENT_ID LTI_PLATFORM_JWKS_URL
  LTI_AUTH_URL LTI_TOKEN_URL LTI_TOOL_BASE_URL
  LTI_TOOL_PRIVATE_KEY (PEM) LTI_TOOL_KID
  EDU_COURSE_DIR (course.json 所在目录，文件名 <course_id>.json)
"""
from __future__ import annotations

import json
import os
import secrets
import time
import urllib.request
from pathlib import Path

import jwt
from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from .scope import deep_link_items, scope_course
from .verify import CLAIM_MESSAGE_TYPE, NonceStore, LaunchError, verify_jwt

DL_CLAIM = "https://purl.imsglobal.org/spec/lti-dl/claim/content_items"
DL_RETURN = "https://purl.imsglobal.org/spec/lti-dl/claim/deep_link_settings"
COURSE_CLAIM = "https://purl.imsglobal.org/spec/lti/claim/custom"

app = FastAPI(title="edu-assembly-lti")
_nonces = NonceStore()
#: deep linking 第一步（校验 + 选题）与第二步（回传 JWT）之间的短期票据。
_pending: dict[str, dict] = {}


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _jwks() -> dict:
    with urllib.request.urlopen(_env("LTI_PLATFORM_JWKS_URL"), timeout=10) as r:
        return json.loads(r.read())


def _course(course_id: str) -> dict:
    path = Path(_env("EDU_COURSE_DIR")) / f"{course_id}.json"
    if not path.exists():
        raise HTTPException(404, f"course not found: {course_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _sign(payload: dict) -> str:
    return jwt.encode(payload, _env("LTI_TOOL_PRIVATE_KEY"), algorithm="RS256",
                      headers={"kid": _env("LTI_TOOL_KID")})


@app.get("/lti/login")
def login(iss: str = "", login_hint: str = "", target_link_uri: str = ""):
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    url = (_env("LTI_AUTH_URL") + "?response_type=id_token&response_mode=form_post"
           f"&scope=openid&client_id={_env('LTI_CLIENT_ID')}"
           f"&redirect_uri={_env('LTI_TOOL_BASE_URL')}/lti/launch"
           f"&login_hint={login_hint}&state={state}&nonce={nonce}"
           f"&lti_message_hint={target_link_uri}")
    return RedirectResponse(url)


def _claims(token: str) -> dict:
    try:
        claims = verify_jwt(token, _jwks(), _env("LTI_CLIENT_ID"),
                            _env("LTI_ISSUER"), _env("LTI_DEPLOYMENT_ID"))
        _nonces.claim(claims["nonce"])
        return claims
    except LaunchError as e:
        raise HTTPException(401, e.reason) from e


@app.post("/lti/launch")
def launch(id_token: str = Form(...)):
    claims = _claims(id_token)
    custom = claims.get(COURSE_CLAIM) or {}
    course_id = custom.get("course_id")
    if not course_id:
        raise HTTPException(400, "missing course_id")
    course = _course(course_id)
    try:
        scoped = scope_course(course, custom.get("section_id"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"course": scoped, "claims": {"sub": claims.get("sub"), "iss": claims.get("iss")}}


@app.post("/lti/deep-link", response_class=HTMLResponse)
def deep_link(id_token: str = Form(default=""), ticket: str = Form(default=""),
              section_id: str = Form(default="")):
    if ticket:
        state = _pending.pop(ticket, None)
        if state is None:
            raise HTTPException(400, "unknown or expired ticket")
        course = _course(state["course_id"])
        iss, deployment, settings = state["iss"], state["deployment"], state["settings"]
    else:
        claims = _claims(id_token)
        if claims.get(CLAIM_MESSAGE_TYPE) != "LtiDeepLinkingRequest":
            raise HTTPException(400, "not a deep linking request")
        custom = claims.get(COURSE_CLAIM) or {}
        course_id = custom.get("course_id")
        if not course_id:
            raise HTTPException(400, "missing course_id")
        course = _course(course_id)
        ticket = secrets.token_urlsafe(24)
        _pending[ticket] = {
            "course_id": course_id,
            "iss": claims["iss"],
            "deployment": claims["https://purl.imsglobal.org/spec/lti/claim/deployment_id"],
            "settings": claims.get(DL_RETURN) or {},
        }
        # 单选组无法“不选”：整门课必须是一个显式选项（value="" → section_id
        # or None），否则「挂载整门课」在 UI 上不可达（spec：整门课或其中章节）。
        options = (
            '<li><label><input type="radio" name="section_id" value=""> 整门课</label></li>'
            + "".join(
                f'<li><label><input type="radio" name="section_id" value="{s["section_id"]}" '
                f'{"checked" if i == 0 else ""}> {s["title"]}</label></li>'
                for i, s in enumerate(course["outline"])))
        return HTMLResponse(
            '<form method="post" action="/lti/deep-link">'
            f'<input type="hidden" name="ticket" value="{ticket}">'
            f'<p>选择要挂载的章节（整门课可不选）：</p><ul>{options}</ul>'
            '<button type="submit">挂载</button></form>')

    try:
        items = deep_link_items(course, section_id or None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    payload = {
        "iss": _env("LTI_CLIENT_ID"),
        "aud": iss,
        "exp": int(time.time()) + 300,
        "nonce": secrets.token_urlsafe(16),
        "https://purl.imsglobal.org/spec/lti/claim/deployment_id": deployment,
        "https://purl.imsglobal.org/spec/lti/claim/message_type": "LtiDeepLinkingResponse",
        "https://purl.imsglobal.org/spec/lti/claim/version": "1.3.0",
        DL_CLAIM: items,
    }
    if settings.get("data"):
        payload["https://purl.imsglobal.org/spec/lti-dl/claim/data"] = settings["data"]
    token = _sign(payload)
    action = settings.get("deep_link_return_url", "")
    return HTMLResponse(
        f'<form id="f" method="post" action="{action}">'
        f'<input type="hidden" name="JWT" value="{token}"></form>'
        '<script>document.getElementById("f").submit()</script>')
