#!/usr/bin/env python3
"""Create a least-privilege Proxmox user, pool, role and API token for disposable VMs."""
import argparse
import hashlib
import http.client
import json
import os
import socket
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

COMMON_PRIVS = [
    "VM.Allocate", "VM.Clone", "VM.Audit", "VM.PowerMgmt", "VM.Console",
    "VM.Config.Options", "VM.Config.Network", "VM.Config.Cloudinit", "Pool.Audit",
]


class Stop(Exception):
    """A condition the user has to act on; the message is the whole story."""


def role_privs(major):
    # Proxmox 9 split guest agent access out of VM.Monitor.
    return COMMON_PRIVS + (["VM.GuestAgent.Audit"] if major >= 9 else ["VM.Monitor"])


def api_url(url):
    """The URL with Proxmox's port filled in; plain http only to this machine, since the password goes over it."""
    parts = urllib.parse.urlsplit(url)
    if not parts.hostname or parts.scheme not in ("http", "https"):
        raise Stop("--url must look like https://<host>:8006")
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost"):
        raise Stop("refusing plain http: the root password would be sent in clear")
    return url.rstrip("/") if parts.port else f"{parts.scheme}://{parts.netloc}:8006"


def fingerprint(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        return ""
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((parts.hostname, parts.port), timeout=10) as raw:
        with ctx.wrap_socket(raw, server_hostname=parts.hostname) as tls:
            return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def normalize(fp):
    return fp.replace(":", "").lower()


def pinned_opener(pin):
    """Opens https only when that very connection presents the pinned certificate, before anything is sent on it."""
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE

    class Connection(http.client.HTTPSConnection):
        def connect(self):
            super().connect()
            seen = hashlib.sha256(self.sock.getpeercert(binary_form=True)).hexdigest()
            if seen != pin:
                self.close()
                raise Stop(f"fingerprint mismatch: host presented {seen}")

    class Handler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(Connection, req, context=ctx)

    return urllib.request.build_opener(Handler())


class Client:
    def __init__(self, url, pin):
        self.base = url + "/api2/json"
        self.pin = pin
        self.headers = {}
        self.opener = pinned_opener(pin)

    def call(self, method, endpoint, **params):
        query = urllib.parse.urlencode(params)
        # Proxmox refuses a body on GET and DELETE, so their parameters go in the URL.
        in_url = method in ("GET", "DELETE")
        url = self.base + endpoint + ("?" + query if query and in_url else "")
        data = query.encode() if query and not in_url else None
        req = urllib.request.Request(url, data=data, method=method, headers=self.headers)
        try:
            with self.opener.open(req, timeout=30) as resp:
                return json.load(resp).get("data")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Stop("authentication failed")
            detail = e.read().decode(errors="replace")[:300]
            raise Stop(f"{method} {endpoint}: {e.code} {e.reason} {detail}")

    def login(self, user, password):
        data = self.call("POST", "/access/ticket", username=user, password=password)
        if data.get("NeedTFA") or "tfa" in str(data.get("ticket", ""))[:40].lower():
            raise Stop("two-factor login is on for this account\n" + manual_commands())
        self.headers = {"Cookie": "PVEAuthCookie=" + data["ticket"], "CSRFPreventionToken": data["CSRFPreventionToken"]}

    def use_token(self, full_id, value):
        self.headers = {"Authorization": f"PVEAPIToken={full_id}={value}"}


def manual_commands():
    return "\n".join([
        "Run these in the node's Shell, using VM.GuestAgent.Audit in place of VM.Monitor on Proxmox 9:",
        "  pveum user add verifier@pve",
        "  pveum pool add verifier",
        '  pveum role add VerifierRole --privs "' + " ".join(role_privs(8)) + '"',
        "  pveum acl modify /pool/verifier --users verifier@pve --roles VerifierRole",
        "  pveum acl modify /storage/<storage> --users verifier@pve --roles PVEDatastoreUser",
        "  pveum acl modify /sdn/zones --users verifier@pve --roles PVESDNUser",
        "  pveum user token add verifier@pve verifier --privsep 0",
    ])


def inspect(c):
    """Read what the setup depends on, changing nothing."""
    version = c.call("GET", "/version")
    major = int(str(version["version"]).split(".")[0])
    nodes = []
    for n in c.call("GET", "/nodes"):
        status = c.call("GET", f"/nodes/{n['node']}/status")
        flags = status.get("cpuinfo", {}).get("flags", "").split()
        storages = c.call("GET", f"/nodes/{n['node']}/storage", content="images", enabled=1)
        nodes.append({"node": n["node"], "kvm": "vmx" in flags or "svm" in flags, "storages": sorted(s["storage"] for s in storages)})
    return {"version": version["version"], "major": major, "nodes": nodes}


def pick_storage(info, wanted):
    known = sorted({s for n in info["nodes"] for s in n["storages"]})
    if wanted:
        if wanted not in known:
            raise Stop(f"storage {wanted!r} cannot hold VM disks; pick a storage from {known}")
        return wanted
    if len(known) != 1:
        raise Stop(f"pick a storage with --storage from {known}")
    return known[0]


def ensure(existing, key, name, create):
    if name in [e[key] for e in existing]:
        return False
    create()
    return True


def refuse_wider_rights(c, uid, quoted, role, expected):
    """The token gets all its user's rights, and a role change reaches everyone who holds it, so stop when either is shared."""
    if not uid.endswith("@pve"):  # root@pam has every right without a grant to show for it
        raise Stop(f"--user must be a user of its own in the pve realm, such as verifier@pve, not {uid}")
    grants = c.call("GET", "/access/acl")
    if uid in [u["userid"] for u in c.call("GET", "/access/users")]:
        extra = sorted(f"{g['roleid']} on {g['path']}" for g in grants if g["ugid"] == uid and (g["path"], g["roleid"]) not in expected)
        groups = c.call("GET", f"/access/users/{quoted}").get("groups") or []
        if extra or groups:
            raise Stop(f"{uid} already has other rights, which the token would get too (grants {extra}, groups {groups}); choose another --user")
    holders = sorted({g["ugid"] for g in grants if g["roleid"] == role and g["ugid"] != uid})
    if holders:
        raise Stop(f"role {role} is also held by {holders}, whose rights would change; choose another --role")


def apply(c, info, a):
    storage = pick_storage(info, a.storage)
    if not any(n["kvm"] for n in info["nodes"]):
        raise Stop("no KVM on any node: virtualization is off in the BIOS, or this host is nested")
    uid = a.user
    privs = ",".join(role_privs(info["major"]))
    quoted = urllib.parse.quote(uid, safe="")
    refuse_wider_rights(c, uid, quoted, a.role, {(f"/pool/{a.pool}", a.role), (f"/storage/{storage}", "PVEDatastoreUser"), ("/sdn/zones", "PVESDNUser")})
    changed = []
    if ensure(c.call("GET", "/access/users"), "userid", uid, lambda: c.call("POST", "/access/users", userid=uid, comment="Automation for disposable VMs")):
        changed.append("user")
    if ensure(c.call("GET", "/pools"), "poolid", a.pool, lambda: c.call("POST", "/pools", poolid=a.pool)):
        changed.append("pool")
    if ensure(c.call("GET", "/access/roles"), "roleid", a.role, lambda: c.call("POST", "/access/roles", roleid=a.role, privs=privs)):
        changed.append("role")
    else:
        c.call("PUT", f"/access/roles/{a.role}", privs=privs)
    c.call("PUT", "/access/acl", path=f"/pool/{a.pool}", users=uid, roles=a.role)
    c.call("PUT", "/access/acl", path=f"/storage/{storage}", users=uid, roles="PVEDatastoreUser")
    if info["major"] >= 8:
        c.call("PUT", "/access/acl", path="/sdn/zones", users=uid, roles="PVESDNUser")

    tokens = [t["tokenid"] for t in c.call("GET", f"/access/users/{quoted}/token")]
    if a.token_name in tokens:
        if not a.rotate:
            raise Stop(f"token {a.token_name} already exists and its value cannot be read back; use --rotate to replace it")
        c.call("DELETE", f"/access/users/{quoted}/token/{a.token_name}")
    made = c.call("POST", f"/access/users/{quoted}/token/{a.token_name}", privsep=0, comment="Automation for disposable VMs")
    path = os.path.expanduser(a.token_out)
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    # mkstemp makes a new 0600 file, so an older file's mode or a symlink at the path can't expose the token.
    fd, fresh = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    with os.fdopen(fd, "w") as f:
        f.write(f"{made['full-tokenid']}={made['value']}\n")
    os.replace(fresh, path)
    changed.append("token")

    probe = Client(a.url, c.pin)
    probe.use_token(made["full-tokenid"], made["value"])
    pool = probe.call("GET", f"/pools/{a.pool}")
    return {"changed": changed, "token_id": made["full-tokenid"], "token_file": path, "storage": storage, "pool_members": len(pool.get("members", []))}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["check", "apply", "add-vm"])
    p.add_argument("--url", required=True)
    p.add_argument("--password-file", help="not needed for the first check, which only shows the fingerprint")
    p.add_argument("--login", default="root@pam")
    p.add_argument("--fingerprint", help="SHA-256 of the host certificate, confirmed by the user; the password goes to no other")
    p.add_argument("--storage")
    p.add_argument("--user", default="verifier@pve")
    p.add_argument("--pool", default="verifier")
    p.add_argument("--role", default="VerifierRole")
    p.add_argument("--token-name", default="verifier")
    p.add_argument("--token-out", default="~/.config/proxmox/verifier.token")
    p.add_argument("--rotate", action="store_true")
    p.add_argument("--vmid", type=int)
    a = p.parse_args(argv)
    try:
        a.url = api_url(a.url)
        seen = fingerprint(a.url)
        if a.fingerprint and normalize(a.fingerprint) != seen:
            raise Stop(f"fingerprint mismatch: host presented {seen}")
        if seen and not a.fingerprint:
            if a.command != "check":
                raise Stop(f"{a.command} needs --fingerprint; run check first and confirm it with the user")
            print(json.dumps({"fingerprint": seen, "next": "confirm it with the user, then run check again with --fingerprint; no password was sent"}, indent=2))
            return 0
        if not a.password_file:
            raise Stop("--password-file is needed to log in")
        with open(os.path.expanduser(a.password_file)) as f:
            password = f.read().rstrip("\r\n")
        c = Client(a.url, seen)
        c.login(a.login, password)
        info = inspect(c)
        if a.command == "check":
            out = {"fingerprint": seen, **info}
        elif a.command == "apply":
            out = apply(c, info, a)
        else:
            if not a.vmid:
                raise Stop("add-vm needs --vmid")
            c.call("PUT", f"/pools/{a.pool}", vms=a.vmid)
            out = {"pool": a.pool, "added": a.vmid}
        print(json.dumps(out, indent=2))
        return 0
    except Stop as e:
        print(str(e), file=sys.stderr)
        return 1
    except (OSError, urllib.error.URLError) as e:
        print(f"cannot reach {a.url}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
