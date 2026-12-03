from pathlib import Path
import tempfile
import unittest

from tools.verify_por1_archive import (
    ARCHIVE, VerificationError, load_archive, sha256, windows_digest,
)


class Por1ArchiveTests(unittest.TestCase):
    def test_lf_and_crlf_match_archived_digest(self):
        data = b"alpha\r\nbeta\r\n"
        self.assertEqual(windows_digest(data), sha256(data))
        self.assertEqual(windows_digest(b"alpha\nbeta\n"), sha256(data))

    def test_preserves_content_and_terminal_newline(self):
        self.assertNotEqual(windows_digest(b"alpha \n"), windows_digest(b"alpha\n"))
        self.assertNotEqual(windows_digest(b"alpha"), windows_digest(b"alpha\n"))

    def test_rejects_mixed_or_stray_carriage_returns(self):
        for data in (b"a\r\nb\n", b"a\rb\n", b"a\r\n\r"):
            with self.subTest(data=data), self.assertRaises(VerificationError):
                windows_digest(data)

    def test_checks_original_archive_bytes(self):
        source = Path(__file__).resolve().parents[1] / ARCHIVE
        metadata, patch = load_archive(source)
        self.assertEqual(len(metadata["target_files"]), 7)
        self.assertEqual(sha256(patch), metadata["patch_sha256"])

    def test_rejects_modified_patch_and_manifest(self):
        source = Path(__file__).resolve().parents[1] / ARCHIVE
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            manifest = directory / "preview-manifest.json"
            manifest.write_bytes((source / manifest.name).read_bytes())
            patch = directory / "candidate-from-baseline.patch"
            patch.write_bytes((source / patch.name).read_bytes() + b" ")
            with self.assertRaisesRegex(VerificationError, "patch SHA-256"):
                load_archive(directory)
            manifest.write_bytes(manifest.read_bytes() + b" ")
            with self.assertRaisesRegex(VerificationError, "manifest SHA-256"):
                load_archive(directory)
