import base64
import hashlib
from html import unescape
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient
from pairing import Pairing, fixed_config
from service import build


class TestPairing(unittest.TestCase):
    def test_pair_and_refresh(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root/"local.json"
            cfg.write_text("{}")
            callback = "https://client.example.test/finish"
            conf = root/"fixed.json"
            conf.write_text(json.dumps(dict(hostname="reader.example.test",redirects=[callback],port=8787)))
            provider = Pairing(fixed_config(conf),root)
            server = build(8787,"unused",cfg,pairing=provider)
            with TestClient(server.streamable_http_app(),base_url="http://127.0.0.1:8787",
                            follow_redirects=False) as c:
                self.assertEqual(c.get("/mcp").status_code,401)
                self.assertEqual(c.get("/.well-known/oauth-protected-resource/mcp").json()["resource"],provider.resource)
                meta = c.get("/.well-known/oauth-authorization-server").json()
                register = urlsplit(meta["registration_endpoint"]).path
                args = dict(redirect_uris=[callback],token_endpoint_auth_method="client_secret_post",
                    grant_types=["authorization_code","refresh_token"],response_types=["code"])
                self.assertEqual(c.post(register,json=dict(args,redirect_uris=["https://other.test/"])).status_code,400)
                client = c.post(register,json=args).json()
                verifier = "a"*48
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
                auth = c.get(urlsplit(meta["authorization_endpoint"]).path,params=dict(
                    client_id=client["client_id"],redirect_uri=callback,code_challenge=challenge,
                    code_challenge_method="S256",resource=provider.resource,state="abc",response_type="code"))
                path = urlsplit(auth.headers["location"]).path
                page = c.get(path)
                local = re.search("approve ([0-9a-f]{12})",page.text)[1]
                self.assertEqual(c.post(path).status_code,200)
                Pairing(fixed_config(conf),root).approve(local)
                complete = c.post(path)
                self.assertEqual(complete.status_code,200)
                self.assertIn("form-action 'self'",complete.headers["content-security-policy"])
                dest = unescape(re.search(r'content="0;url=([^"]+)"',complete.text)[1])
                self.assertEqual(parse_qs(urlsplit(dest).query)["state"],["abc"])
                self.assertTrue(dest.startswith(callback+"?"))
                self.assertEqual(c.post(path).status_code,404)
                code = parse_qs(urlsplit(dest).query)["code"][0]
                endpoint = urlsplit(meta["token_endpoint"]).path
                creds = dict(client_id=client["client_id"],client_secret=client["client_secret"])
                data = dict(creds,code=code,grant_type="authorization_code",code_verifier=verifier,
                            redirect_uri=callback,resource=provider.resource)
                self.assertEqual(c.post(endpoint,data=dict(data,code_verifier="b"*48)).status_code,400)
                result = c.post(endpoint,data=data)
                self.assertEqual(result.status_code,200,result.text[:100] if result.status_code!=200 else "")
                self.assertEqual(c.post(endpoint,data=data).status_code,400)
                tokens = result.json()
                restarted = Pairing(fixed_config(conf),root)
                self.assertTrue(restarted.get("refresh",tokens["refresh_token"]))
                other = Pairing(dict(fixed_config(conf),hostname="other.example.test"),root)
                self.assertFalse(other.get("refresh",tokens["refresh_token"]))
                def discover(token):
                    return c.post("/mcp",headers={"Authorization":"Bearer "+token,
                       "Accept":"application/json, text/event-stream"},
                       json=dict(jsonrpc="2.0",id=1,method="tools/list"))
                self.assertEqual(len(discover(tokens["access_token"]).json()["result"]["tools"]),7)
                refresh = dict(creds,refresh_token=tokens["refresh_token"],grant_type="refresh_token")
                updated = c.post(endpoint,data=refresh)
                self.assertEqual(updated.status_code,200)
                self.assertEqual(c.post(endpoint,data=refresh).status_code,400)
                provider.reset()
                self.assertEqual(discover(updated.json()["access_token"]).status_code,401)
