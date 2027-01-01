"""GitHub updates for installer-managed copies. Runs with only Python's standard library."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
REPO = "keshavDixit0511/video-editing-engine-ai"
REPO_ID = 1513503889
API = "https://api.github.com/repos/" + REPO
BASE = "2cb801ca1e66c0ac3b130ee24ad4fc4eea1deb49"
# Set the public SHA-256 certificate fingerprint and increment for each signed release.
PUBLISHER = ""
RELEASE = 0
SIGNATURE = "installer/ReelsStudioUpdate.ps1"
BASE_TREE = "f0fd6fce95bcef0a03d5827873cde85423d7750f"
MANIFEST = "studio-files.txt"
RESTART = 73
MARKER = ".reels-studio-install"
LIMIT = 16 * 1024 * 1024
REQUIRED = {MANIFEST, "Open Studio.cmd", "engine.cmd", "studio_update.py", "studio.py", "engine.py",
            "requirements.txt", "package.json", "package-lock.json", "vision_setup.py"}
ALLOWED = re.compile(
    r"(?:[a-zA-Z][a-zA-Z_0-9]*\.py|(?:Open Studio|engine|Edit Short|Editing Guide)\.cmd|"
    r"Auto Mix Guide\.html|reel\.html|(?:README|ENGINE_REVIEW)\.md|(?:package|package-lock)\.json|"
    r"(?:studio-files|requirements)\.txt|(?:Auto Mix Screenshots|samples/cutaways)/[a-zA-Z0-9_-]+\.png)"
)


class UpdateError(Exception):
    pass


def managed(root):
    return (root / MARKER).is_file() and not (root / ".git").exists()


def valid_name(name):
    if not ALLOWED.fullmatch(name) or Path(name).is_reserved():
        raise UpdateError("The update contains an unsupported file path.")
    return name


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise UpdateError("Invalid GitHub revision or file ID.")
    return value


def git_id(data):
    # Match Git's blob identifiers. HTTPS to GitHub is the trust boundary.
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def app_bytes(path):
    """Compare text in Git's LF representation, including Windows checkout builds."""
    data = path.read_bytes()
    return data if path.suffix.lower() == ".png" else data.replace(b"\r\n", b"\n")


def release_digest(files):
    """Bind each relative path to its SHA-256 content hash, independent of checkout EOLs."""
    index = {n: hashlib.sha256(data).hexdigest() for n, data in files.items()}
    return hashlib.sha256(json.dumps(index, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_authenticode(path):
    # PowerShell inspects the signature as data. Never invoke the downloaded script.
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = """
$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath $env:REELS_SIGNATURE
if ($s.Status -ne 'Valid' -or !$s.TimeStamperCertificate) { exit 1 }
[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($s.SignerCertificate.RawData)).Replace('-','')
"""
    result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", command],
                            env=dict(os.environ, REELS_SIGNATURE=str(path)), capture_output=True,
                            timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if (result.returncode or not re.fullmatch("[A-F0-9]{64}", PUBLISHER)
            or result.stdout.strip() != PUBLISHER.encode()):
        raise UpdateError("Windows could not verify the expected publisher and timestamp.")


def verify_release(signature, files):
    expected = b"# Reels Studio SHA256 " + release_digest(files).encode()
    if signature.partition(b"\r\n")[0] != expected:
        raise UpdateError("The publisher manifest does not match this update.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Release.ps1"
        path.write_bytes(signature)
        check_authenticode(path)
    # The release number is part of the signed updater source.
    source = files["studio_update.py"]
    version = re.search(rb"(?m)^RELEASE = ([0-9]+)$", source)
    if not version or int(version[1]) < RELEASE:
        raise UpdateError("Refusing an older signed release.")
    if not re.search(rb'(?m)^PUBLISHER = "[A-F0-9]{64}"$', source):
        raise UpdateError("Refusing an update that disables publisher verification.")


def inventory(data):
    names = [valid_name(s) for s in data.decode("utf8").splitlines()]
    if (len(names) > 256 or len(set(n.casefold() for n in names)) != len(names)
            or not REQUIRED.issubset(names)):
        raise UpdateError("The application file list is incomplete or ambiguous.")
    return names


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def store(path, data):
    atomic(path, json.dumps(data, sort_keys=True).encode("utf8"))


def load(path):
    return json.loads(path.read_text("utf8"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise UpdateError("Unexpected redirect while checking GitHub.")


class GitHub:
    def read(self, url, limit):
        request = urllib.request.Request(url, headers={"User-Agent": "ReelsStudio-Updates/1",
                                         "Accept": "application/vnd.github+json"})
        with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise UpdateError("GitHub returned a larger file than expected.")
        return data

    def api(self, suffix):
        return json.loads(self.read(API + suffix, 6 * 1024 * 1024))

    def latest(self, current):
        branch="stable" if getattr(self,"stable_only",False) else "main"
        try:
            head = self.api("/commits/"+branch)
        except urllib.error.HTTPError as error:
            if branch=="stable" and error.code in (404,422):
                raise UpdateError("Waiting for the first stable release. Your current build remains installed.") from error
            raise
        revision = identifier(head["sha"])
        if revision == current:
            return None
        if self.api("")["id"] != REPO_ID:
            raise UpdateError("The GitHub repository identity has changed.")
        base = identifier(current or BASE)
        comparison = self.api("/compare/" + base + "..." + revision + "?per_page=1")
        if branch=="stable" and comparison["status"]=="behind":
            return None
        if comparison["status"] != "ahead" or comparison["merge_base_commit"]["sha"] != base:
            raise UpdateError("This revision is not a forward update. The current version was kept.")
        tree = identifier(head["commit"]["tree"]["sha"])
        return revision, self.tree(tree)

    def tree(self, tree):
        index = self.api("/git/trees/" + identifier(tree) + "?recursive=1")
        if index["sha"] != tree or index.get("truncated", True):
            raise UpdateError("GitHub returned an incomplete file list.")
        blobs = {item["path"]: identifier(item["sha"]) for item in index["tree"]
                 if item["type"] == "blob" and item["mode"] in ("100644", "100755")
                 and 0 <= item.get("size", -1) <= LIMIT}
        return blobs

    def signature(self, revision):
        return self.read("https://raw.githubusercontent.com/{}/{}/{}".format(
            REPO, identifier(revision), SIGNATURE), 128 * 1024)

    def download(self, revision, name):
        url = "https://raw.githubusercontent.com/{}/{}/{}".format(
            REPO, identifier(revision), urllib.parse.quote(valid_name(name)))
        return self.read(url, LIMIT)


def regular(path):
    # Reject symlinks and Windows junctions, including broken ones.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise UpdateError("Refusing to update through a linked folder or file.")


class Updater:
    def __init__(self, root=ROOT):
        self.root = root.resolve()
        if not managed(self.root):
            raise UpdateError("Updates are available only for the Windows installer copy.")
        self.folder = self.root / ".updates"
        regular(self.folder)
        self.folder.mkdir(exist_ok=True)
        self.cache = self.folder / "blobs"
        regular(self.cache)
        self.state = self.folder / "installed.json"
        self.pending = self.folder / "pending.json"
        self.journal = self.folder / "transaction.json"
        self.stable = self.folder / "stable-only"
        self.paused = self.folder / "paused"
        self.failed = self.folder / "failed.json"
        self.rollback = self.folder / "previous.json"
        self.notice = self.folder / "notice.txt"
        self.log = self.folder / "updates.log"

    def note(self, text):
        atomic(self.notice, text.encode("utf8"))
        with self.log.open("a", encoding="utf8") as out:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), text, file=out)

    def target(self, name):
        path = self.root / valid_name(name)
        for parent in path.relative_to(self.root).parents:
            regular(self.root / parent)
        regular(path)
        return path

    def info(self):
        return load(self.state)

    def remember(self, data, expected):
        if git_id(data) != expected:
            raise UpdateError("A file failed integrity verification. The current version was kept.")
        atomic(self.cache / identifier(expected), data)

    def retrieve(self, digest):
        path = self.cache / identifier(digest)
        regular(path)
        data = path.read_bytes()
        if git_id(data) != digest:
            raise UpdateError("A downloaded file changed before installation.")
        return data

    def initialize(self):
        files = {n: git_id(app_bytes(self.target(n))) for n in inventory(app_bytes(self.target(MANIFEST)))}
        store(self.state, dict(revision="", files=files))
        for path in (self.pending, self.rollback, self.journal):
            path.unlink(missing_ok=True)

    @staticmethod
    def changes(before, after):
        return sorted(n for n in set(before) | set(after) if before.get(n) != after.get(n))

    def select_channel(self,stable):
        if self.pending.exists() or self.journal.exists():
            raise UpdateError("Finish or cancel the pending update before switching channels.")
        if stable:
            self.stable.touch()
        else:
            self.stable.unlink(missing_ok=True)

    def check(self, remote=None, automatic=False):
        """Read only public GitHub metadata and changed blobs, never upload local files."""
        if self.pending.exists():
            return "An update is ready. Restart Studio to apply it."
        if remote is None:
            remote=GitHub()
            remote.stable_only=self.stable.exists()
        current = self.info()
        latest = remote.latest(current["revision"])
        if latest is None:
            return "Studio is up to date."
        revision, tree = latest
        if automatic and self.failed.exists() and load(self.failed)["revision"] == revision:
            return "The last update failed. See Log, or choose Check now to retry."
        if current.pop("legacy", False):
            # Use the original release's hashes for files left in place. A user's
            # custom template must never become our idea of the factory version.
            originals = remote.tree(BASE_TREE)
            for name, digest in originals.items():
                if ALLOWED.fullmatch(name):
                    current["files"].setdefault(name, digest)
            store(self.state, current)
        try:
            if tree[MANIFEST] == current["files"][MANIFEST]:
                manifest = app_bytes(self.target(MANIFEST))
            else:
                manifest = remote.download(revision, MANIFEST)
            if git_id(manifest) != tree[MANIFEST]:
                raise UpdateError("The application file list failed verification.")
            wanted = {n: identifier(tree[n]) for n in inventory(manifest)}
        except KeyError as ex:
            raise UpdateError("A required application file is missing from the update.") from ex
        total = 0
        for name in self.changes(current["files"], wanted):
            if name not in wanted:
                continue
            digest = wanted[name]
            if (self.cache / digest).exists() and git_id((self.cache / digest).read_bytes()) == digest:
                continue
            data = manifest if name == MANIFEST else remote.download(revision, name)
            total += len(data)
            if total > 64 * 1024 * 1024:
                raise UpdateError("Update too large. Use the latest Windows installer.")
            self.remember(data, digest)
        if wanted == current["files"]:
            current["revision"] = revision
            store(self.state, current)
            return "Studio is up to date."
        if PUBLISHER:
            if SIGNATURE not in tree:
                raise UpdateError("Missing publisher signature. Waiting for a signed release.")
            signature = remote.signature(revision)
            self.verify_candidate(current["files"], wanted, signature)
            atomic(self.folder / "release.ps1", signature)
        store(self.pending, dict(revision=revision, files=wanted))
        return "Update " + revision[:8] + " is ready. Restart Studio to apply it."

    def verify_candidate(self, before, after, signature):
        files = {n: (app_bytes(self.target(n)) if before.get(n) == digest else self.retrieve(digest))
                 for n, digest in after.items()}
        verify_release(signature, files)

    def environment(self, state):
        """Select the dependency set belonging to this revision, retaining the old one for rollback."""
        venv, modules = self.root / ".venv", self.root / "node_modules"
        if state.get("python"):
            venv = self.folder / ("py-" + identifier(state["python"])[:12])
        if state.get("node"):
            modules = self.folder / ("js-" + identifier(state["node"])[:12]) / "node_modules"
        scripts = venv / "Scripts"
        env = dict(os.environ, REELS_NODE_MODULES=str(modules), PYTHONDONTWRITEBYTECODE="1",
                   PATH=os.pathsep.join([str(scripts), str(modules / ".bin"), os.environ["PATH"]]))
        return scripts / "python.exe", env

    def run(self, args, state, timeout=120):
        _, env = self.environment(state)
        with self.log.open("a", encoding="utf8") as out:
            result = subprocess.run(args, cwd=self.root, env=env, stdout=out, stderr=subprocess.STDOUT,
                                    timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise UpdateError("An installation check failed. See the update log.")

    def dependencies(self, before, after, changes):
        # Never mutate the Python installation used by the launcher or an active project.
        if "requirements.txt" in changes:
            after["python"] = after["files"]["requirements.txt"]
            python, _ = self.environment(after)
            uv = self.root / ".tools/uv.exe"
            if not python.exists():
                self.run([uv, "venv", "--python", sys._base_executable, python.parent.parent], before)
            self.run([uv, "pip", "install", "--python", python, "-r",
                      self.cache / after["python"]], before, timeout=1800)
        if {"package.json", "package-lock.json"}.intersection(changes):
            after["node"] = git_id("".join(after["files"][n] for n in ("package.json","package-lock.json")).encode())
            package = self.folder / ("js-" + after["node"][:12])
            for name in ("package.json", "package-lock.json"):
                digest = after["files"][name]
                data = self.retrieve(digest) if name in changes else app_bytes(self.target(name))
                if git_id(data) != digest:
                    raise UpdateError("Local package files have changed.")
                atomic(package / name, data)
            node = self.root / ".tools/node"
            self.run([node / "node.exe", node / "node_modules/npm/bin/npm-cli.js", "ci", "--prefix",
                      package, "--no-audit", "--no-fund"], before, timeout=1200)
            self.run([node / "node.exe", package / "node_modules/hyperframes/bin/hyperframes.mjs",
                      "browser", "ensure"], after, timeout=1200)

    def health(self, state, changes):
        python, _ = self.environment(state)
        if "vision_setup.py" in changes:
            self.run([python, "vision_setup.py"], state, timeout=1200)
        self.run([python, "-m", "unittest", "discover"], state, timeout=240)
        self.run([python, "studio.py", "--check"], state)
        if {"requirements.txt", "local_analysis.py"}.intersection(changes):
            self.run([python, "engine.py", "doctor"], state)
        else:
            self.run([python, "engine.py", "edit", "--help"], state)

    def write_files(self, files, changes):
        for name in changes:
            path = self.target(name)
            if name in files:
                atomic(path, self.retrieve(files[name]))
            else:
                path.unlink(missing_ok=True)

    def recover(self):
        """A journal exists only while replacing files. Restore it even if the PC lost power."""
        if not self.journal.exists():
            return
        transaction = load(self.journal)
        old = transaction["old"]
        self.write_files(old["files"], transaction["changes"])
        store(self.state, old)
        self.pending.unlink(missing_ok=True)
        self.journal.unlink()
        self.note("Update interrupted. Studio restored your previous version.")

    def activate(self, target, restoring=False):
        before = self.info()
        after = dict(before, **target) if not restoring else target
        changes = self.changes(before["files"], after["files"])
        if not REQUIRED.issubset(after["files"]):
            raise UpdateError("Incomplete update.")
        for name in changes:
            path = self.target(name)
            if name in after["files"]:
                content = self.retrieve(after["files"][name])
                if name.endswith(".py"):
                    compile(content, name, "exec")
            if name not in before["files"]:
                if path.exists():
                    raise UpdateError("A local file already uses the name " + name)
            else:
                data = app_bytes(path)
                if git_id(data) != before["files"][name]:
                    raise UpdateError("Locally modified file kept: " + name)
                self.remember(data, before["files"][name])
        if not restoring:
            if PUBLISHER:
                self.verify_candidate(before["files"], after["files"], (self.folder / "release.ps1").read_bytes())
            self.dependencies(before, after, changes)
        store(self.journal, {"old": before, "changes": changes})
        try:
            self.write_files(after["files"], changes)
            self.health(after, changes)
            if not restoring:
                store(self.rollback, before)
            store(self.state, after)
            self.pending.unlink(missing_ok=True)
            self.journal.unlink()
        except Exception:
            self.recover()
            raise
        if restoring:
            self.rollback.unlink(missing_ok=True)
            self.note("Previous version restored. Automatic updates are paused.")
        else:
            self.note("Installed update " + (after["revision"][:8] or "from Setup") + ".")

    def request_restore(self):
        if not self.rollback.exists():
            raise UpdateError("There is no earlier version to restore.")
        self.paused.touch()
        store(self.pending, {"restore": True})

    def apply_pending(self):
        self.recover()
        if not self.pending.exists():
            return
        pending = {}
        try:
            pending = load(self.pending)
            if pending.get("restore"):
                self.activate(load(self.rollback), restoring=True)
            else:
                self.activate(pending)
                self.failed.unlink(missing_ok=True)
        except Exception as ex:
            if self.journal.exists():
                raise  # Do not start a mixed version if even recovery failed.
            self.pending.unlink(missing_ok=True)
            if isinstance(pending, dict) and pending.get("revision"):
                store(self.failed, {"revision": pending["revision"]})
            self.note("Update skipped. " + str(ex))

    def enable_legacy(self, bundle):
        """Convert the first Windows release without reinstalling any tools or model files."""
        if self.state.exists():
            raise UpdateError("Updates are already enabled.")
        original = {"Open Studio.cmd": "acef0917ca3abcb15ec2c33fac5274762646a9f0",
                    "engine.cmd": "d53dda14f04182940a75dcd01aadba6c0d2600cb",
                    "studio.py": "57c45aa10ba7aeb1e486083bbc49eec38ff82c04"}
        added = (MANIFEST, "studio_update.py", "test_updates.py")
        for name, digest in original.items():
            data = app_bytes(self.target(name))
            if git_id(data) != digest and data != app_bytes(bundle / name):
                raise UpdateError("Locally modified " + name + " was preserved. Check your installation.")
        for name in added:
            if self.target(name).exists() and app_bytes(self.target(name)) != app_bytes(bundle / name):
                raise UpdateError("A local file already uses the name " + name)
        # Bootstrap files only. The online check handles subsequent changes from main.
        changes = [*added, *original]
        backup = {n: self.target(n).read_bytes() if self.target(n).exists() else None for n in changes}
        try:
            for name in changes:
                atomic(self.target(name), (bundle / name).read_bytes())
            files = {n: git_id(app_bytes(self.target(n))) for n in changes}
            store(self.state, dict(revision="", files=files, legacy=True))
        except Exception:
            for name, content in backup.items():
                if content is None:
                    self.target(name).unlink(missing_ok=True)
                else:
                    atomic(self.target(name), content)
            raise


@contextlib.contextmanager
def instance(root):
    """One installation session covers Studio, its render children and the CLI."""
    import msvcrt
    with (root / ".setup.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as ex:
            raise UpdateError("Close the other Studio window or let the current render finish.") from ex
        yield


def main(args):
    if args == ["--enable"]:
        Updater(Path.cwd()).enable_legacy(ROOT)
        return 0
    u = Updater()
    if args == ["--check-update"]:
        print(u.check())
        return 0
    if args == ["--init"]:
        u.initialize()
        return 0
    with instance(ROOT):
        if args and args[0] == "engine":
            u.recover()
            python, env = u.environment(u.info())
            return subprocess.call([python, ROOT / "engine.py", *args[1:]], env=env)
        while True:
            u.apply_pending()
            python, env = u.environment(u.info())
            code = subprocess.call([python, ROOT / "studio.py"], cwd=ROOT, env=env)
            if code != RESTART:
                return code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except UpdateError as error:
        sys.exit(str(error))
