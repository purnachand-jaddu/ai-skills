"""Runs proxmox_setup.py against a fake Proxmox API."""
import contextlib
import io
import json
import os
import shutil
import ssl
import stat
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import build_template as bt
import proxmox_setup as ps


class Fake:
    def __init__(self, major=8, tfa=False, flags="fpu vmx", storages=("local-lvm",), token_exists=False):
        self.major, self.tfa, self.flags, self.storages = major, tfa, flags, storages
        self.users, self.pools, self.roles, self.acls, self.writes = [], [], [], [], []
        self.grants, self.groups = [], []
        self.tokens = ["verifier"] if token_exists else []


def serve(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, data, code=200):
            body = json.dumps({"data": data}).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def form(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            return {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}

        def route(self):
            path = urllib.parse.urlsplit(self.path).path.removeprefix("/api2/json")
            if self.command == "GET" and int(self.headers.get("Content-Length") or 0):
                self.rfile.read(int(self.headers["Content-Length"]))
                return self.reply(None, 501)
            form = self.form() if self.command != "GET" else {}
            auth = self.headers.get("Authorization", "")
            if self.command != "GET" and path != "/access/ticket":
                fake.writes.append((self.command, path, form))
            if path == "/access/ticket":
                if form.get("password") != "secret":
                    return self.reply(None, 401)
                return self.reply({"ticket": "PVE:x", "CSRFPreventionToken": "c", **({"NeedTFA": 1} if fake.tfa else {})})
            if auth and path != "/pools/verifier":
                return self.reply(None, 403)
            if path == "/version":
                return self.reply({"version": f"{fake.major}.2.4"})
            if path == "/nodes":
                return self.reply([{"node": "pve"}])
            if path == "/nodes/pve/status":
                return self.reply({"cpuinfo": {"flags": fake.flags}})
            if path == "/nodes/pve/storage":
                return self.reply([{"storage": s} for s in fake.storages])
            if path == "/access/users" and self.command == "GET":
                return self.reply([{"userid": u} for u in fake.users])
            if path == "/access/users":
                fake.users.append(form["userid"])
            if path == "/pools" and self.command == "GET":
                return self.reply([{"poolid": p} for p in fake.pools])
            if path == "/pools":
                fake.pools.append(form["poolid"])
            if path == "/access/roles" and self.command == "GET":
                return self.reply([{"roleid": r} for r in fake.roles])
            if path == "/access/roles":
                fake.roles.append(form["roleid"])
            if path == "/access/acl" and self.command == "GET":
                return self.reply(fake.grants)
            if path == "/access/users/verifier%40pve":
                return self.reply({"groups": fake.groups})
            if path == "/access/acl":
                fake.acls.append(form["path"])
            if path.endswith("/token") and self.command == "GET":
                return self.reply([{"tokenid": t} for t in fake.tokens])
            if "/token/" in path and self.command == "POST":
                fake.tokens.append("verifier")
                return self.reply({"full-tokenid": "verifier@pve!verifier", "value": "uuid-value"})
            if "/token/" in path and self.command == "DELETE":
                fake.tokens.remove("verifier")
            if path == "/pools/verifier" and self.command == "GET":
                return self.reply({"members": []})
            return self.reply(None)

        do_GET = do_POST = do_PUT = do_DELETE = route

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class Setup(unittest.TestCase):
    def run_cmd(self, fake, *args, password="secret"):
        srv = serve(fake)
        self.addCleanup(srv.shutdown)
        d = tempfile.mkdtemp()
        pw = os.path.join(d, "pw")
        with open(pw, "w") as f:
            f.write(password + "\n")
        self.token = os.path.join(d, "conf", "t.token")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ps.main([args[0], "--url", f"http://127.0.0.1:{srv.server_port}", "--password-file", pw, "--token-out", self.token, *args[1:]])
        return code, out.getvalue(), err.getvalue()

    def test_check_changes_nothing(self):
        fake = Fake()
        code, out, _ = self.run_cmd(fake, "check")
        self.assertEqual(code, 0)
        self.assertEqual(fake.writes, [])
        self.assertTrue(json.loads(out)["nodes"][0]["kvm"])

    def test_apply_creates_all_and_keeps_token_off_stdout(self):
        fake = Fake()
        code, out, _ = self.run_cmd(fake, "apply")
        self.assertEqual(code, 0)
        self.assertEqual(fake.users, ["verifier@pve"])
        self.assertEqual(fake.acls, ["/pool/verifier", "/storage/local-lvm", "/sdn/zones"])
        self.assertNotIn("uuid-value", out)
        self.assertEqual(stat.S_IMODE(os.stat(self.token).st_mode), 0o600)
        with open(self.token) as f:
            self.assertEqual(f.read(), "verifier@pve!verifier=uuid-value\n")

    def test_token_file_is_private_even_when_one_was_there(self):
        d = tempfile.mkdtemp()
        old, other = os.path.join(d, "t.token"), os.path.join(d, "other")
        with open(other, "w") as f:
            f.write("mine")
        os.symlink(other, old)
        self.assertEqual(self.run_cmd(Fake(), "apply", "--token-out", old)[0], 0)
        self.assertEqual(stat.S_IMODE(os.lstat(old).st_mode), 0o600)
        with open(other) as f:
            self.assertEqual(f.read(), "mine")

    @unittest.skipUnless(shutil.which("openssl"), "needs openssl")
    def test_password_only_goes_to_a_confirmed_certificate(self):
        d = tempfile.mkdtemp()
        cert, key = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=x", "-days", "1", "-keyout", key, "-out", cert], check=True, capture_output=True)
        srv = serve(Fake())
        self.addCleanup(srv.shutdown)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        url = f"https://127.0.0.1:{srv.server_port}"
        out = io.StringIO()
        with mock.patch.object(srv.RequestHandlerClass, "do_POST") as post, contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ps.main(["check", "--url", url, "--password-file", cert]), 0)
            for command in ("apply", "add-vm"):
                self.assertEqual(ps.main([command, "--url", url, "--password-file", cert]), 1)
        post.assert_not_called()
        self.assertEqual(json.loads(out.getvalue())["fingerprint"], ps.fingerprint(url))
        good = ps.Client(url, ps.fingerprint(url))
        good.login("root@pam", "secret")
        with mock.patch.object(srv.RequestHandlerClass, "do_POST") as post, self.assertRaisesRegex(ps.Stop, "fingerprint mismatch"):
            ps.Client(url, "0" * 64).login("root@pam", "secret")
        post.assert_not_called()

    def test_apply_stops_before_changing_anything_when_rights_are_shared(self):
        admin, wide, group, role = Fake(), Fake(), Fake(), Fake()
        admin.users = wide.users = group.users = ["verifier@pve"]
        wide.grants = [{"path": "/pool/verifier", "ugid": "verifier@pve", "roleid": "Administrator"}]
        admin.grants = [{"path": "/", "ugid": "verifier@pve", "roleid": "Administrator"}]
        group.groups = ["admins"]
        role.grants = [{"path": "/vms", "ugid": "someone@pve", "roleid": "VerifierRole"}]
        for fake, want in [(admin, "already has other rights"), (wide, "Administrator on /pool/verifier"), (group, "already has other rights"), (role, "also held by")]:
            code, _, err = self.run_cmd(fake, "apply")
            self.assertEqual((code, fake.writes), (1, []))
            self.assertIn(want, err)

    def test_apply_refuses_a_user_outside_the_pve_realm(self):
        fake = Fake()
        code, _, err = self.run_cmd(fake, "apply", "--user", "root@pam")
        self.assertEqual((code, fake.writes), (1, []))
        self.assertIn("pve realm", err)

    def test_template_build_waits_for_tasks_and_reports_a_failed_one(self):
        c = mock.Mock()
        c.call.return_value = {"status": "stopped", "exitstatus": "OK"}
        bt.finish(c, "pve", None)
        c.call.assert_not_called()
        bt.finish(c, "pve", "UPID:pve:1")
        c.call.assert_called_once()
        c.call.return_value = {"status": "stopped", "exitstatus": "can't lock file"}
        with self.assertRaisesRegex(ps.Stop, "can't lock file"):
            bt.finish(c, "pve", "UPID:pve:1")

    def test_template_build_reports_a_missing_password_file(self):
        args = ["--url", "http://127.0.0.1:1", "--password-file", "/nonexistent", "--fingerprint", "0", "--storage", "s", "--bridge", "b",
                "--image-url", "https://x.example/i.img", "--sha256", "0", "--ip", "10.0.0.2/24", "--gateway", "10.0.0.1", "--ssh-key", "k"]
        err = io.StringIO()
        with mock.patch("sys.argv", ["build_template.py", *args]), contextlib.redirect_stderr(err):
            self.assertEqual(bt.main(), 1)
        self.assertIn("/nonexistent", err.getvalue())

    def test_apply_can_be_rerun_on_its_own_user(self):
        fake = Fake(token_exists=True)
        fake.users = ["verifier@pve"]
        fake.grants = [{"path": "/pool/verifier", "ugid": "verifier@pve", "roleid": "VerifierRole"}]
        self.assertEqual(self.run_cmd(fake, "apply", "--rotate")[0], 0)

    def test_url_rules(self):
        self.assertEqual(ps.api_url("https://pve.example/"), "https://pve.example:8006")
        with self.assertRaisesRegex(ps.Stop, "plain http"):
            ps.api_url("http://pve.example:8006")

    def test_role_matches_version(self):
        self.assertIn("VM.Monitor", ps.role_privs(8))
        self.assertNotIn("VM.Monitor", ps.role_privs(9))
        self.assertIn("VM.GuestAgent.Audit", ps.role_privs(9))

    def test_existing_token_is_not_replaced_without_rotate(self):
        fake = Fake(token_exists=True)
        code, _, err = self.run_cmd(fake, "apply")
        self.assertEqual(code, 1)
        self.assertIn("--rotate", err)
        self.assertEqual(self.run_cmd(fake, "apply", "--rotate")[0], 0)

    def test_stops(self):
        for fake, args, password, want in [
            (Fake(), ["check"], "wrong", "authentication failed"),
            (Fake(tfa=True), ["check"], "secret", "pveum user token add"),
            (Fake(storages=("a", "b")), ["apply"], "secret", "pick a storage"),
            (Fake(), ["apply", "--storage", "nope"], "secret", "cannot hold VM disks"),
            (Fake(flags="fpu"), ["apply"], "secret", "no KVM"),
        ]:
            code, _, err = self.run_cmd(fake, *args, password=password)
            self.assertEqual(code, 1, want)
            self.assertIn(want, err)
            self.assertEqual(fake.tokens, [], want)


if __name__ == "__main__":
    unittest.main()
