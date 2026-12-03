"""Synthetic firmware-pair and system transaction tests; no vehicle fixtures."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("http-gateway", "http-gateway-b2b")
MOCK = r'''import json,os,sys
from pathlib import Path
root=Path(os.environ['MOCK_ROOT']); db=root/'system.json'
state=json.loads(db.read_text()); name=sys.argv[1]; args=sys.argv[2:]
def save():db.write_text(json.dumps(state))
if name=='id':print('943' if args[-1]=='sint_sec_http-gateway' else '942' if args[-1]=='sint_sec_http-gateway-b2b' else '0')
elif name in ('socat','nsenter'):pass
elif name=='systemd-run':state['restore_launch']=args;save()
elif name=='ip':
    family=args[0]
    if args[1:4]==['route','show','table']:
        if family not in state.get('missing_uplinks',[]):print('default via 192.0.2.1 dev fixture0')
    elif args[1:3]==['rule','show']:
        for key,value in state['rules'].items():
            if key.startswith(family+':'):print(key.split(':')[1]+': '+value)
    else:
        action=args[2]; key=family+':'+args[args.index('pref')+1]
        if action=='add':state['rules'][key]='from all '+' '.join(args[5:])
        elif action=='del':state['rules'].pop(key,None)
        else:sys.exit(8)
        save()
elif name=='systemctl':
    action=args[0]; unit=args[-1]
    if action=='show':
        prop=args[args.index('-p')+1]
        if prop=='LoadState':print('LoadState=not-found' if unit=='http-gateway-public-v5-restore.service' else 'LoadState=loaded')
        elif prop=='ExecStart':print('ExecStart={ path=/lge/app_ro/http-gateway/'+unit.removesuffix('.service')+' ; argv[]=fixture ; }')
        else:sys.exit(8)
    elif action=='is-active':sys.exit(0 if state['services'][unit] else 3)
    elif action in ('start','stop'):
        state['services'][unit]=action=='start';save()
    elif action!='daemon-reload':sys.exit(8)
else:sys.exit(8)
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gateway-profile-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.package = self.root / "package"
        self.package.mkdir()
        self.source = self.root / "factory"
        self.source.mkdir()
        self.candidate = self.root / "candidate"
        self.state = self.root / "state"
        self.runtime = self.root / "systemd"
        self.ca = self.root / "ca.pem"
        self.ca.write_text("fixture CA bundle\n")
        for name in ("profiles.sh", "libgateway_tls.so", "resolv.conf"):
            shutil.copyfile(ROOT / name, self.package / name)
        self.inputs, self.outputs = {}, {}
        rows = []
        for variant in ("factory", "factory-3001"):
            for name in NAMES:
                before = ("original " + variant + name).encode()
                after = ("patched " + variant + name).encode()
                self.inputs[variant, name], self.outputs[variant, name] = before, after
                rows.append(f"{name} {variant} {sha(before)} {sha(after)} {len(before)} {len(after)} unused\n")
        (self.package / "targets.tsv").write_text("".join(rows))
        self.select("factory")
        patcher = '#!/bin/sh\nset -eu\ncase "$(sha256sum "$2" | cut -d " " -f1)" in\n'
        for key, before in self.inputs.items():
            patcher += sha(before) + ') printf %s ' + shlex.quote(self.outputs[key].decode()) + ' > "$2";;\n'
        (self.package / "patch_binary.sh").write_text(patcher + '*)exit 1;;\nesac\n')
        text = (ROOT / "manage.sh").read_text()
        text = text.replace("COPY=/lge/app_rw/http-gateway-public-v5", "COPY=" + str(self.candidate))
        text = text.replace("STATE=/data/lge/http-gateway-public-v5-state", "STATE=" + str(self.state))
        text = text.replace("/run/systemd/system/", str(self.runtime) + "/")
        text = text.replace("/etc/ssl/certs/ca-certificates.crt", str(self.ca))
        (self.package / "manage.sh").write_text(text)
        self.boot = (ROOT / "boot-restore.sh").read_text()
        self.boot = self.boot.replace("BASE=/lge/app_rw/http-gateway-public-v5", "BASE=" + str(self.candidate))
        self.boot = self.boot.replace("STATE=/data/lge/http-gateway-public-v5-state", "STATE=" + str(self.state))
        self.boot = self.boot.replace("RUNTIME=/run/systemd/system", "RUNTIME=" + str(self.runtime))
        self.boot = self.boot.replace("PROC=/proc", "PROC=" + str(self.root / "proc"))
        self.boot = self.boot.replace("PATH=/usr/sbin:/usr/bin:/sbin:/bin", "PATH=$PATH")
        self.boot = self.boot.replace("/etc/ssl/certs/ca-certificates.crt", str(self.ca))
        (self.package / "boot-restore.sh").write_text(self.boot)
        files = sorted(self.package.iterdir())
        (self.package / "SHA256SUMS").write_text("".join(sha(p.read_bytes()) + "  " + p.name + "\n" for p in files))
        commands = self.root / "commands"
        commands.mkdir()
        mock = self.root / "mock.py"
        mock.write_text(MOCK)
        for name in ("id", "socat", "systemctl", "ip", "systemd-run", "nsenter"):
            p = commands / name
            p.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + " " + shlex.quote(str(mock)) + " " + name + ' "$@"\n')
            p.chmod(0o755)
        self.env = dict(os.environ, PATH=str(commands) + os.pathsep + os.environ["PATH"],
                        MOCK_ROOT=str(self.root), GATEWAY_SOURCE=str(self.source))
        self.system = self.root / "system.json"
        self.system.write_text(json.dumps({"rules": {}, "services": {n + ".service": True for n in NAMES}}))
        boot_id = self.root / "proc/sys/kernel/random/boot_id"
        boot_id.parent.mkdir(parents=True)
        boot_id.write_text("synthetic-boot-id\n")

    def select(self, variant):
        for name in NAMES:
            (self.source / name).write_bytes(self.inputs[variant, name])

    def run_action(self, action, success=True, script="manage.sh"):
        result = subprocess.run(["sh", str(self.package / script), action], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_both_firmwares_apply_boot_check_and_rollback(self):
        for variant in ("factory", "factory-3001"):
            with self.subTest(variant=variant):
                self.select(variant)
                self.assertIn("FACTORY_PROFILE=" + variant, self.run_action("preflight").stdout)
                self.run_action("apply")
                for name in NAMES:
                    self.assertEqual((self.candidate / name).read_bytes(), self.outputs[variant, name])
                self.assertEqual((self.candidate / "resolv.conf").read_bytes(), (ROOT / "resolv.conf").read_bytes())
                self.assertIn("RESTORE_PROFILE=" + variant, self.run_action("check", script="boot-restore.sh").stdout)
                self.assertEqual(len(json.loads(self.system.read_text())["rules"]), 5)
                self.run_action("rollback")
                self.run_action("rollback")
                self.assertEqual(json.loads(self.system.read_text())["rules"], {})
                self.assertTrue(all(json.loads(self.system.read_text())["services"].values()))
                for name in NAMES:
                    self.assertEqual((self.source / name).read_bytes(), self.inputs[variant, name])
                shutil.rmtree(self.candidate)
                shutil.rmtree(self.state)

    def test_reject_mixed_factory_pair_without_mutation(self):
        (self.source / NAMES[1]).write_bytes(self.inputs["factory-3001", NAMES[1]])
        self.run_action("apply", False)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.candidate.exists())

    def test_reject_mixed_patched_pair_on_boot(self):
        self.run_action("apply")
        (self.candidate / NAMES[1]).write_bytes(self.outputs["factory-3001", NAMES[1]])
        self.run_action("check", False, "boot-restore.sh")

    def test_reject_changed_saved_dropin_on_boot(self):
        self.run_action("apply")
        (self.state / "dropin-http-gateway.service").write_text("external change\n")
        self.run_action("check", False, "boot-restore.sh")

    def test_reject_changed_candidate_on_boot(self):
        self.run_action("apply")
        (self.candidate / NAMES[0]).write_bytes(b"unknown program")
        self.run_action("check", False, "boot-restore.sh")

    def test_reject_symlink_factory(self):
        p = self.source / NAMES[0]
        other = self.source / "real-file"
        p.rename(other)
        p.symlink_to(other)
        self.run_action("preflight", False)

    def test_ipv4_only_and_missing_uplink(self):
        data = json.loads(self.system.read_text())
        data["missing_uplinks"] = ["-6"]
        self.system.write_text(json.dumps(data))
        self.assertIn("public access uses IPv4", self.run_action("preflight").stdout)
        data["missing_uplinks"] = ["-4", "-6"]
        self.system.write_text(json.dumps(data))
        self.run_action("apply", False)
        self.assertFalse(self.state.exists())
        self.assertEqual(json.loads(self.system.read_text()), data)

    def test_wlan_pmtu_skips_firewall_commands(self):
        self.run_action("apply")
        (self.candidate / "persist.enabled").touch()
        iptables = self.root / "commands/iptables"
        iptables.write_text('#!/bin/sh\nprintf called > "$MOCK_ROOT/firewall-called"\nexit 99\n')
        iptables.chmod(0o755)
        self.run_action("pmtu", script="boot-restore.sh")
        self.assertIn("PMTU_SKIPPED", (self.candidate / "boot-restore.log").read_text())
        self.assertFalse((self.root / "firewall-called").exists())

    def test_package_marker_launches_script_from_retained_package(self):
        self.run_action("apply")
        (self.package / "persist.enabled").touch()
        self.run_action("launch", script="boot-restore.sh")
        args = json.loads(self.system.read_text())["restore_launch"]
        self.assertEqual(args[-3:], ["/bin/sh", str(self.package / "boot-restore.sh"), "restore"])
        self.assertIn("--property=RequiresMountsFor=" + str(self.candidate) + " " + str(self.package), args)


if __name__ == "__main__":
    unittest.main()
