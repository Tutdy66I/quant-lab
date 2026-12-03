"""Verify the published POR-1 archive without importing any quant-lab code."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ARCHIVE = Path("archive/por-1-offline-2026-12")
BASELINE = "0fa96ca5efe5fdb0c96f734b6b9a115e07808aff"
MANIFEST_SHA256 = "cec83c7bc4233469958e084efd945488f84385851da8ec0e4c3de46607f42742"
BASE_FILES = (
    "strategies/market_data.py",
    "strategies/paper_trader.py",
    "tests/test_paper_runtime.py",
)


class VerificationError(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def windows_digest(data: bytes) -> str:
    """Hash uniform LF or CRLF text as CRLF; never discard stray CR."""
    lf = data.replace(b"\r\n", b"\n")
    if b"\r" in lf or (b"\r\n" in data and lf.count(b"\n") != data.count(b"\r\n")):
        raise VerificationError("mixed or invalid line endings")
    return sha256(lf.replace(b"\n", b"\r\n"))


def load_archive(directory: Path) -> tuple[dict, bytes]:
    manifest = (directory / "preview-manifest.json").read_bytes()
    if sha256(manifest) != MANIFEST_SHA256:
        raise VerificationError("archive manifest SHA-256 does not match the published pin")
    metadata = json.loads(manifest)
    if metadata["baseline_commit"] != BASELINE:
        raise VerificationError("unexpected baseline commit")
    patch = (directory / "candidate-from-baseline.patch").read_bytes()
    if sha256(patch) != metadata["patch_sha256"]:
        raise VerificationError("archive patch SHA-256 does not match the manifest")
    return metadata, patch


def run_git(directory: Path, args: list[str], stdin: bytes | None = None) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(directory), *args],
        input=stdin,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise VerificationError(f"git {args[0]} failed: {detail}")
    return result.stdout


def verify(repo: Path) -> list[str]:
    metadata, patch = load_archive(repo / ARCHIVE)
    try:
        run_git(repo, ["cat-file", "-e", f"{BASELINE}^{{commit}}"])
    except VerificationError as exc:
        raise VerificationError(
            "fixed baseline missing; use a full checkout containing " + BASELINE
        ) from exc

    with tempfile.TemporaryDirectory(prefix="quant-lab-por1-") as temporary:
        root = Path(temporary)
        for name in BASE_FILES:
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(run_git(repo, ["cat-file", "blob", f"{BASELINE}:{name}"]))
        # Do not apply against HEAD or any working tree. The authenticated bytes
        # are applied only to the temporary reconstruction of the fixed base.
        run_git(root, ["apply", "--check", "--whitespace=nowarn", "-"], patch)
        run_git(root, ["apply", "--whitespace=nowarn", "-"], patch)

        expected = metadata["target_files"]
        actual = {item.relative_to(root).as_posix() for item in root.rglob("*") if item.is_file()}
        if actual != set(expected):
            raise VerificationError("reconstructed file set does not match the manifest")
        for name, digest in sorted(expected.items()):
            if windows_digest((root / name).read_bytes()) != digest:
                raise VerificationError(f"reconstructed SHA-256 mismatch: {name}")
    return sorted(expected)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        files = verify(args.repo.resolve())
    except (OSError, VerificationError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"OK: manifest, patch and {len(files)}/{len(files)} reconstructed files (CRLF SHA-256)")
    for name in files:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
