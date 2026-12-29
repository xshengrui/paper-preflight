"""Create a source zip and checksums from a locally built wheel and sdist."""

import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BASE = "paper_preflight-1.2.0"
WHEEL = DIST / (BASE + "-py3-none-any.whl")
SDIST = DIST / (BASE + ".tar.gz")
SOURCE = DIST / "paper-preflight-1.2.0-source.zip"
PREFIX = "paper-preflight-1.2.0/"


def normalize_sdist():
    """Archive headers from setuptools may contain the builder's login."""
    buffer = io.BytesIO()
    with tarfile.open(SDIST) as src, tarfile.open(fileobj=buffer, mode="w:gz") as dest:
        for entry in src:
            if not (entry.isfile() or entry.isdir()):
                raise ValueError("Unexpected sdist entry type")
            content = src.extractfile(entry) if entry.isfile() else None
            entry.uid = entry.gid = 0
            entry.uname = entry.gname = ""
            entry.mtime = 0
            entry.pax_headers = {}
            dest.addfile(entry, content)
    clean = SDIST.with_suffix(".normalized")
    with clean.open("xb") as out:
        out.write(buffer.getvalue())
    clean.replace(SDIST)
    with tarfile.open(SDIST) as package:
        if any(m.uid or m.gid or m.uname or m.gname for m in package):
            raise ValueError("Archive ownership data survived normalization")


def main():
    normalize_sdist()
    files = []
    for name in (
        "paper_preflight",
        "examples",
        "assets",
        "benchmark",
        "skills",
        "tests",
        "tools",
        ".github",
    ):
        for path in (ROOT / name).rglob("*"):
            if (
                path.is_file()
                and not path.is_symlink()
                and path.suffix
                in {
                    ".py",
                    ".json",
                    ".tex",
                    ".bib",
                    ".tsv",
                    ".txt",
                    ".svg",
                    ".png",
                    ".jpg",
                    ".pdf",
                    ".md",
                    ".yml",
                }
            ):
                if not any(
                    x.startswith(".") and x != ".github"
                    for x in path.relative_to(ROOT).parts
                ):
                    files.append(path.relative_to(ROOT).as_posix())
    files += [
        ".gitignore",
        "pyproject.toml",
        "MANIFEST.in",
        "README.md",
        "README_CN.md",
        "AUDIT_PREP.md",
        "LICENSE",
    ]
    with tarfile.open(SDIST) as package:
        for name in files:
            if name == ".gitignore":
                continue
            if (
                package.extractfile(BASE + "/" + name).read()
                != (ROOT / name).read_bytes()
            ):
                raise ValueError("Stale source distribution: " + name)
    with zipfile.ZipFile(WHEEL) as wheel:
        if wheel.testzip() or b"Requires-Dist:" in wheel.read(
            BASE + ".dist-info/METADATA"
        ):
            raise ValueError("Unexpected wheel contents")
        for name in files:
            if (
                name.startswith("paper_preflight/")
                and wheel.read(name) != (ROOT / name).read_bytes()
            ):
                raise ValueError("Stale wheel: " + name)
        resources = BASE + ".data/data/share/paper-preflight/"
        for name in (
            "README.md",
            "README_CN.md",
            "AUDIT_PREP.md",
            "assets/architecture.png",
            "benchmark/README.md",
            "skills/paper-preflight/SKILL.md",
        ):
            if wheel.read(resources + name) != (ROOT / name).read_bytes():
                raise ValueError("Stale wheel resource: " + name)
    with zipfile.ZipFile(SOURCE, "x") as out:
        for name in sorted(files):
            info = zipfile.ZipInfo(PREFIX + name)
            info.external_attr = 0o100644 << 16
            out.writestr(
                info, (ROOT / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED
            )
    with (DIST / "SHA256SUMS").open("x", encoding="ascii") as out:
        for path in (WHEEL, SDIST, SOURCE):
            print(
                hashlib.sha256(path.read_bytes()).hexdigest(),
                path.name,
                sep="  ",
                file=out,
            )


if __name__ == "__main__":
    main()
