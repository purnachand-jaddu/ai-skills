#!/usr/bin/env python3
"""Build a Proxmox VM from an Ubuntu cloud image with a desktop, then turn it into a template."""
import argparse
import os
import shlex
import subprocess
import sys
import time
import urllib.parse

import proxmox_setup as ps

DESKTOP = r"""set -e
export DEBIAN_FRONTEND=noninteractive
cloud-init status --wait >/dev/null || true
apt-get update -qq
apt-get install -y -qq --no-install-recommends xfce4 xfce4-panel xfce4-terminal lightdm lightdm-gtk-greeter dbus-x11 xserver-xorg xserver-xorg-video-fbdev xserver-xorg-video-vesa "linux-modules-extra-$(uname -r)" imagemagick x11-utils qemu-guest-agent >/dev/null
mkdir -p /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nautologin-user=%s\nautologin-session=xfce\n' "$1" > /etc/lightdm/lightdm.conf.d/50-autologin.conf
systemctl set-default graphical.target
apt-get clean
"""

# The cloud image's kernel has no display driver without modules-extra, so prove the session starts before freezing it.
CHECK = "sleep 15; systemctl is-active lightdm && sudo env DISPLAY=:0 XAUTHORITY=/var/run/lightdm/root/:0 xdpyinfo >/dev/null && echo display-ok"
ISO_STORAGE, ISO_DIR = "local", "/var/lib/vz/template/iso"
RESET = "cloud-init clean --logs && truncate -s 0 /etc/machine-id"


def wait_task(c, node, upid, timeout=1800):
    deadline = time.time() + timeout
    path = f"/nodes/{node}/tasks/{urllib.parse.quote(upid, safe='')}/status"
    while time.time() < deadline:
        s = c.call("GET", path)
        if s.get("status") == "stopped":
            if s.get("exitstatus") != "OK":
                raise ps.Stop(f"task failed: {s.get('exitstatus')}")
            return
        time.sleep(3)
    raise ps.Stop(f"task timed out: {upid}")


def finish(c, node, result):
    """Waits when the call started a task; older Proxmox versions do these two at once and return nothing."""
    if str(result or "").startswith("UPID:"):
        wait_task(c, node, result)


def ssh(a, ip, *cmd, stdin=None):
    base = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=10", "-i", a.ssh_key]
    if a.jump:
        base += ["-J", a.jump]
    return subprocess.run(base + [f"{a.user}@{ip}", *cmd], input=stdin, text=True, capture_output=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ["url", "password-file", "image-url", "sha256", "bridge", "ip", "gateway", "ssh-key", "storage"]:
        p.add_argument("--" + flag, required=True)
    p.add_argument("--node", default="pve")
    p.add_argument("--vmid", type=int, default=9000)
    p.add_argument("--name", default="ubuntu-desktop-template")
    p.add_argument("--user", default="verifier", help="not admin: Ubuntu already has that group, so cloud-init cannot create the user")
    p.add_argument("--pool", default="verifier")
    p.add_argument("--disk", default="30G")
    p.add_argument("--jump", help="user@host the guest is reachable through")
    p.add_argument("--login", default="root@pam")
    p.add_argument("--fingerprint", required=True)
    a = p.parse_args()
    try:
        c = ps.Client(ps.api_url(a.url), ps.normalize(a.fingerprint))
        with open(os.path.expanduser(a.password_file)) as f:
            c.login(a.login, f.read().rstrip("\r\n"))
        image = os.path.basename(urllib.parse.urlsplit(a.image_url).path)
        have = [v["volid"] for v in c.call("GET", f"/nodes/{a.node}/storage/{ISO_STORAGE}/content", content="iso")]
        volid = f"{ISO_STORAGE}:iso/{image}"
        if volid not in have:
            print("downloading", image, flush=True)
            wait_task(c, a.node, c.call("POST", f"/nodes/{a.node}/storage/{ISO_STORAGE}/download-url", content="iso", filename=image, url=a.image_url, checksum=a.sha256, **{"checksum-algorithm": "sha256"}), 1800)
        with open(os.path.expanduser(a.ssh_key) + ".pub") as f:
            key = urllib.parse.quote(f.read().strip(), safe="")
        print("creating VM", a.vmid, flush=True)
        wait_task(c, a.node, c.call("POST", f"/nodes/{a.node}/qemu", vmid=a.vmid, name=a.name, memory=4096, cores=4, cpu="host", ostype="l26", pool=a.pool,
                                    scsihw="virtio-scsi-single", scsi0=f"{a.storage}:0,import-from={ISO_DIR}/{image},discard=on", ide2=f"{a.storage}:cloudinit", boot="order=scsi0",
                                    agent="enabled=1", net0=f"virtio,bridge={a.bridge}", vga="std", ciuser=a.user, sshkeys=key, ipconfig0=f"ip={a.ip},gw={a.gateway}", nameserver="1.1.1.1"))
        finish(c, a.node, c.call("PUT", f"/nodes/{a.node}/qemu/{a.vmid}/resize", disk="scsi0", size=a.disk))
        wait_task(c, a.node, c.call("POST", f"/nodes/{a.node}/qemu/{a.vmid}/status/start"))
        ip = a.ip.split("/")[0]
        for _ in range(60):
            if ssh(a, ip, "true").returncode == 0:
                break
            time.sleep(5)
        else:
            raise ps.Stop("guest never answered SSH")
        print("installing desktop", flush=True)
        r = ssh(a, ip, "sudo", "bash", "-s", "--", shlex.quote(a.user), stdin=DESKTOP)
        if r.returncode != 0:
            raise ps.Stop("desktop install failed: " + r.stdout[-800:] + r.stderr[-800:])
        ssh(a, ip, "sudo", "reboot")
        time.sleep(20)
        for _ in range(60):
            if ssh(a, ip, "true").returncode == 0:
                break
            time.sleep(5)
        else:
            raise ps.Stop("guest never came back after the reboot")
        r = ssh(a, ip, CHECK)
        if "display-ok" not in r.stdout:
            raise ps.Stop("desktop did not start: " + r.stdout[-400:] + r.stderr[-400:])
        r = ssh(a, ip, "sudo", "sh", "-c", shlex.quote(RESET))
        if r.returncode != 0:
            raise ps.Stop("could not reset cloud-init and the machine id, so clones would share them: " + r.stderr[-400:])
        ssh(a, ip, "sudo", "poweroff")
        for _ in range(60):
            if c.call("GET", f"/nodes/{a.node}/qemu/{a.vmid}/status/current")["status"] == "stopped":
                break
            time.sleep(3)
        else:
            raise ps.Stop("guest did not power off")
        finish(c, a.node, c.call("POST", f"/nodes/{a.node}/qemu/{a.vmid}/template"))
        print("template ready", a.vmid)
        return 0
    except ps.Stop as e:
        print(e, file=sys.stderr)
        return 1
    except OSError as e:  # urllib's URLError is one
        print(f"cannot reach {a.url}, or read a file: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
