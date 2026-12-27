"""Isolated update, migration, crash and rollback tests. No internet or installed copy needed."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import studio_update as updates


class Repository:
    def __init__(self, files, revision="a"*40):
        self.files = files
        self.revision = revision
        self.downloaded = []

    def latest(self, current):
        if current != self.revision:
            return self.revision, {n:updates.git_id(data) for n,data in self.files.items()}

    def download(self, revision, name):
        assert revision == self.revision
        self.downloaded.append(name)
        return self.files[name]


class UpdateTests(unittest.TestCase):
    def setUp(self):
        publisher = patch.object(updates, "PUBLISHER", "")
        publisher.start()
        self.addCleanup(publisher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / updates.MARKER).touch()
        self.files = {name:b"# test\n" for name in updates.REQUIRED}
        self.files["reel.html"] = b"<p>original</p>"
        self.files[updates.MANIFEST] = "\n".join(sorted(self.files)).encode()
        for name, data in self.files.items():
            (self.root/name).write_bytes(data)
        self.studio = self.root/"studio.py"
        self.up = updates.Updater(self.root)
        self.up.initialize()
        self.up.health = Mock()
        self.remote = Repository({**self.files,"studio.py":b"print(1)\n"})

    def test_speech_updates_verify_local_model(self):
        self.up.run = Mock()
        updates.Updater.health(self.up, self.up.info(), {"requirements.txt"})
        self.assertEqual(self.up.run.call_args.args[0][1:], ["engine.py","doctor"])

    def test_code_only_update_and_restore(self):
        for folder in ["raw videos","style reference","B-roll","export",".studio",".cache",".venv","node_modules"]:
            (self.root/folder).mkdir()
            (self.root/folder/"keep").write_bytes(b"user")
        self.up.run = Mock()
        self.up.check(self.remote)
        self.assertEqual(self.remote.downloaded,["studio.py"])
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])
        self.up.apply_pending()
        self.assertEqual(self.studio.read_bytes(),b"print(1)\n")
        self.up.run.assert_not_called()
        self.assertIn("up to date",self.up.check(self.remote))
        self.up.request_restore()
        self.up.apply_pending()
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])
        self.assertTrue(self.up.paused.exists())
        self.assertEqual([p.read_bytes() for p in self.root.glob("*/keep")],[b"user"]*8)

    def test_metadata_only_push(self):
        self.up.check(Repository(self.files))
        self.assertFalse(self.up.pending.exists())
        self.assertEqual(self.up.info()["revision"],"a"*40)

    def test_update_from_offline_does_not_break_studio(self):
        remote=Mock()
        remote.latest.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.up.check(remote)
        self.assertFalse(self.up.pending.exists())
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])

    def test_bad_hash_and_tampering(self):
        with patch.object(self.remote,"download",return_value=b"substitution"):
            with self.assertRaises(updates.UpdateError):
                self.up.check(self.remote)
        self.assertFalse(self.up.pending.exists())
        self.up.check(self.remote)
        for blob in self.up.cache.iterdir():
            blob.write_bytes(b"corrupt")
        self.up.apply_pending()
        self.assertFalse(self.up.pending.exists())
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])

    def test_local_customization_is_protected(self):
        self.up.check(self.remote)
        self.studio.write_bytes(b"local")
        self.up.apply_pending()
        self.assertEqual(self.studio.read_bytes(),b"local")
        self.assertIn("Locally modified",self.up.notice.read_text("utf8"))

    def test_malformed_and_reserved_paths(self):
        for value in ["../engine.py","C:/escape.py",r"..\bad.py","raw videos/x.py",
                      ".studio/settings.json","setup.exe","installer/Build.ps1","samples/../clip.png"]:
            with self.assertRaises(updates.UpdateError):
                updates.valid_name(value)
        with self.assertRaises(updates.UpdateError):
            updates.inventory(self.files[updates.MANIFEST]+b"\nSTUDIO.py")

    def test_addition_and_removal(self):
        new={**self.files, "tool.py":b"pass\n"}
        del new["reel.html"]
        new[updates.MANIFEST]="\n".join(sorted(new)).encode()
        self.up.check(Repository(new))
        self.up.apply_pending()
        self.assertTrue((self.root/"tool.py").exists())
        self.assertFalse((self.root/"reel.html").exists())
        self.up.request_restore()
        self.up.apply_pending()
        self.assertFalse((self.root/"tool.py").exists())
        self.assertEqual((self.root/"reel.html").read_bytes(), self.files["reel.html"])

    def test_failed_health_check_reverts_files(self):
        self.up.check(self.remote)
        self.up.health.side_effect=updates.UpdateError("Bad candidate")
        self.up.apply_pending()
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])
        self.assertEqual(self.up.info()["revision"],"")
        self.assertFalse(self.up.journal.exists())

    def test_interrupted_write_recovers_on_start(self):
        self.up.check(self.remote)
        self.up.health.side_effect=KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.up.apply_pending()
        self.assertTrue(self.up.journal.exists())
        updates.Updater(self.root).apply_pending()
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])
        self.assertFalse(self.up.journal.exists())

    def test_dependency_failure_preserves_live_environment(self):
        self.remote.files["requirements.txt"]=b"example==1"
        self.up.check(self.remote)
        self.up.run=Mock(side_effect=updates.UpdateError("Download failed"))
        self.up.apply_pending()
        self.assertNotIn("python",self.up.info())
        self.assertEqual(self.studio.read_bytes(),self.files["studio.py"])

    def test_python_dependency_update_is_isolated(self):
        self.remote.files["requirements.txt"]=b"example==1"
        self.up.check(self.remote)
        self.up.run=Mock()
        self.up.apply_pending()
        python,_=self.up.environment(self.up.info())
        self.assertTrue(python.is_relative_to(self.up.folder))
        self.assertEqual(self.up.run.call_count,2)
        self.up.request_restore()
        self.up.apply_pending()
        self.assertTrue(self.up.environment(self.up.info())[0].is_relative_to(self.root/".venv"))

    def test_reject_redirected_repository_or_history(self):
        remote=updates.GitHub()
        head={"sha":"a"*40}
        for responses in ([head,{"id":123}], [head,{"id":updates.REPO_ID},{"status":"behind"}]):
            with patch.object(remote,"api",side_effect=responses):
                with self.assertRaises(updates.UpdateError):
                    remote.latest(updates.BASE)

    def test_failed_build_waits_for_retry_or_next_push(self):
        self.up.health.side_effect=updates.UpdateError("Bad candidate")
        self.up.check(self.remote)
        self.up.apply_pending()
        self.assertIn("retry",self.up.check(self.remote,automatic=True))
        self.assertFalse(self.up.pending.exists())
        self.up.health.side_effect=None
        self.up.check(self.remote)
        self.up.apply_pending()
        self.assertEqual(self.up.info()["revision"],self.remote.revision)
        self.assertFalse(self.up.failed.exists())

    def test_legacy_migration_keeps_custom_templates(self):
        self.up.state.unlink()
        self.files["test_updates.py"]=b"# tests\n"
        bundle=self.root/"bundle"
        bundle.mkdir()
        for name, data in self.files.items():
            (bundle/name).write_bytes(data)
        old=self.root/"reel.html"
        old.write_bytes(b"my template")
        self.up.enable_legacy(bundle)
        self.remote.tree=Mock(return_value={name:updates.git_id(data) for name,data in self.files.items()})
        self.remote.files["reel.html"]=b"new template"
        self.up.check(self.remote)
        self.up.apply_pending()
        self.assertEqual(old.read_bytes(),b"my template")
        self.assertIn("Locally modified",self.up.notice.read_text("utf8"))

    def test_windows_line_endings_match_github(self):
        self.studio.write_bytes(b"# test\r\n")
        self.up.initialize()
        self.up.check(Repository(self.files))
        self.assertFalse(self.up.pending.exists())

    def test_signed_mode_rejects_missing_proof(self):
        with patch.object(updates, "PUBLISHER", "A"*64):
            with self.assertRaisesRegex(updates.UpdateError, "Missing publisher"):
                self.up.check(self.remote)
            self.assertFalse(self.up.pending.exists())

    def test_signed_update_rechecked_before_activation(self):
        pin = "A"*64
        source = ('PUBLISHER = "'+pin+'"\nRELEASE = 2\n').encode()
        self.remote.files["studio_update.py"] = source
        proof = b"# Reels Studio SHA256 "+updates.release_digest(self.remote.files).encode()+b"\r\n"
        self.remote.files[updates.SIGNATURE] = proof
        self.remote.signature = Mock(return_value=proof)
        with patch.object(updates, "PUBLISHER", pin), patch.object(updates, "RELEASE", 1), \
                patch.object(updates, "check_authenticode") as verify:
            self.up.check(self.remote)
            self.assertTrue(self.up.pending.exists())
            (self.up.folder/"release.ps1").write_bytes(b"tampered")
            self.up.apply_pending()
            self.assertEqual(self.studio.read_bytes(), self.files["studio.py"])
            self.up.check(self.remote)
            self.up.apply_pending()
            self.assertEqual(self.studio.read_bytes(), b"print(1)\n")
            self.assertEqual(verify.call_count, 3)

    def test_publisher_mismatch_and_downgrade(self):
        files = {"studio_update.py": b'PUBLISHER = "'+b"A"*64+b'"\nRELEASE = 1\n'}
        proof = b"# Reels Studio SHA256 "+updates.release_digest(files).encode()+b"\r\n"
        with patch.object(updates, "RELEASE", 2), patch.object(updates, "check_authenticode"):
            with self.assertRaisesRegex(updates.UpdateError, "older signed"):
                updates.verify_release(proof, files)
            with self.assertRaisesRegex(updates.UpdateError, "does not match"):
                updates.verify_release(proof, dict(files, extra=b"unsafe"))
        process = Mock(returncode=0, stdout=b"B"*64)
        with patch.object(updates, "PUBLISHER", "A"*64), \
                patch.object(updates.subprocess, "run", return_value=process), \
                patch.dict(updates.os.environ, SystemRoot="Windows"):
            with self.assertRaisesRegex(updates.UpdateError, "publisher"):
                updates.check_authenticode(self.studio)

    def test_no_auto_update_for_development_checkout(self):
        (self.root/".git").mkdir()
        with self.assertRaises(updates.UpdateError):
            updates.Updater(self.root)
