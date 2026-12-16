"""Single-owner OAuth provider for the MCP SDK. Local approval, never a web password."""
from contextlib import closing
import hashlib
from html import escape
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams,
    AuthorizeError, RefreshToken, RegistrationError, TokenError, construct_redirect_uri)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.responses import HTMLResponse


def fixed_config(path="fixed.json"):
    settings = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    host = settings["hostname"]
    if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,61}\.)+[a-z]{2,63}", host):
        raise ValueError("Invalid hostname")
    redirects = settings["redirects"]
    if not redirects or not isinstance(redirects, list):
        raise ValueError("Specify the exact OAuth callback URL")
    for uri in redirects:
        parts = urlsplit(uri)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment
                or any(ord(c)<=32 or ord(c)==127 for c in uri)
                or "*" in uri or not uri.isascii() or "\\" in uri):
            raise ValueError("Use exact HTTPS callbacks")
    if not 1024 <= settings["port"] <= 65535:
        raise ValueError("Invalid loopback port")
    return settings


class Pairing:
    def __init__(self, settings, folder):
        self.origin = "https://" + settings["hostname"]
        self.resource = self.origin + "/mcp"
        self.redirects = set(settings["redirects"])
        self.task = settings.get("task") or ""
        self.writer_only = settings.get("writer_only", False)
        if type(self.writer_only) is not bool or (self.writer_only and not self.task):
            raise ValueError("Dedicated writer requires an isolated task")
        self.work = None
        if self.task:
            from workbench import Task
            self.work = Task(self.task)
        identity = json.dumps([self.resource,sorted(self.redirects),self.task,
                               self.work.identity if self.work else None])
        if self.writer_only:
            identity += ":writer-only"
        self.db = Path(folder)/("oauth-"+self.digest(identity)[:24]+".sqlite")
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, expires REAL, data TEXT, PRIMARY KEY(kind,id))")
            db.commit()

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def put(self, kind, key, data, ttl):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM records WHERE expires<=?",(time.time(),))
            if kind in ("client","pending") and db.execute(
                    "SELECT count(*) FROM records WHERE kind=?", (kind,)).fetchone()[0] >= 256:
                if kind == "client":
                    raise RegistrationError("invalid_client_metadata","Registration capacity reached")
                raise AuthorizeError("temporarily_unavailable")
            db.execute("INSERT INTO records VALUES (?,?,?,?)",
                       (kind,self.digest(key),time.time()+ttl,json.dumps(data)))

    def get(self, kind, key, consume=False):
        with closing(sqlite3.connect(self.db)) as db, db:
            query = ("DELETE FROM records WHERE kind=? AND id=? AND expires>? RETURNING data"
                     if consume else "SELECT data FROM records WHERE kind=? AND id=? AND expires>?")
            row = db.execute(query,(kind,self.digest(key),time.time())).fetchone()
            return json.loads(row[0]) if row else None

    def reset(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM records")

    def settings(self):
        return AuthSettings(issuer_url=self.origin,resource_server_url=self.resource,
            validate_token_resource=True,required_scopes=["project"],
            client_registration_options=ClientRegistrationOptions(enabled=True,
                valid_scopes=["project"], default_scopes=["project"]),
            revocation_options=RevocationOptions(enabled=True))

    async def register_client(self, client_info):
        if not client_info.redirect_uris or any(str(u) not in self.redirects for u in client_info.redirect_uris):
            raise RegistrationError("invalid_redirect_uri","Callback not configured locally")
        self.put("client",client_info.client_id,client_info.model_dump(mode="json"),365*86400)

    async def get_client(self, client_id):
        data = self.get("client",client_id)
        return OAuthClientInformationFull(**data) if data else None

    async def authorize(self, client, params):
        if (str(params.redirect_uri) not in self.redirects or params.resource not in (None,self.resource)
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}",params.code_challenge)):
            raise AuthorizeError("invalid_request","Check callback, resource and S256 challenge")
        ticket = secrets.token_urlsafe(32)
        code = secrets.token_hex(6)
        self.put("pending",ticket,dict(client=client.client_id,code=code,
            params=params.model_dump(mode="json")),300)
        self.put("local",code,dict(ticket=ticket,callback=str(params.redirect_uri)),300)
        return self.origin+"/pair/"+ticket

    def approve(self, code):
        data = self.get("local",code,True)
        if not data or not self.get("pending",data["ticket"]):
            raise ValueError("Unknown or expired request")
        self.put("approved",data["ticket"],True,300)

    async def pair(self, request):
        ticket = request.path_params["ticket"]
        info = self.get("pending",ticket)
        headers = {"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                   "Content-Security-Policy":"default-src 'none'; form-action 'self'; frame-ancestors 'none'"}
        if not info:
            return HTMLResponse("Request expired",status_code=404,headers=headers)
        if request.method == "POST" and self.get("approved",ticket,True):
            if not self.get("pending",ticket,True):
                return HTMLResponse("Request expired",status_code=410,headers=headers)
            params = AuthorizationParams(**info["params"])
            code = secrets.token_urlsafe(32)
            self.put("code",code,dict(client_id=info["client"],expires_at=time.time()+90,
                scopes=["project"],resource=self.resource,code_challenge=params.code_challenge,
                redirect_uri=str(params.redirect_uri),
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly),90)
            # Chromium applies form-action to cross-origin 303 redirects too.
            # Finish the local POST before navigating to the approved callback.
            dest = escape(construct_redirect_uri(str(params.redirect_uri),
                code=code,state=params.state), quote=True)
            return HTMLResponse(f'<meta http-equiv="refresh" content="0;url={dest}">'
                                f'<a href="{dest}">Return to client</a>',headers=headers)
        name = "ProjectWriter" if self.writer_only else "ProjectReader"
        return HTMLResponse(f"<h1>{name}</h1>Only for a connection you started. "
            "Approve this code on your own computer with <code>bridge.cmd approve "+
            info["code"]+"</code> within five minutes. Never approve a code sent by someone else."
            "<form method=post><button>Continue after local approval</button></form>",headers=headers)

    async def load_authorization_code(self, client, authorization_code):
        data = self.get("code",authorization_code)
        if data and data["client_id"] == client.client_id:
            return AuthorizationCode(code=authorization_code,**data)

    def issue(self, client_id):
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        for kind,key,ttl in (("access",access,1800),("refresh",refresh,30*86400)):
            self.put(kind,key,dict(client_id=client_id,scopes=["project"],
                expires_at=int(time.time())+ttl,resource=self.resource),ttl)
        return OAuthToken(access_token=access,token_type="Bearer",expires_in=1800,
                          refresh_token=refresh,scope="project")

    async def exchange_authorization_code(self, client, authorization_code):
        if not self.get("code",authorization_code.code,True):
            raise TokenError("invalid_grant")
        return self.issue(client.client_id)

    async def load_refresh_token(self, client, refresh_token):
        data = self.get("refresh",refresh_token)
        if data and data["client_id"] == client.client_id:
            return RefreshToken(token=refresh_token,**data)

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        if set(scopes or [])-{"project"} or not self.get("refresh",refresh_token.token,True):
            raise TokenError("invalid_grant")
        return self.issue(client.client_id)

    async def load_access_token(self, token):
        data = self.get("access",token)
        return AccessToken(token=token,**data) if data else None

    async def revoke_token(self, token):
        self.get("access" if isinstance(token,AccessToken) else "refresh",token.token,True)
