"""Source-package boundary tests; no Azure access or release build."""

from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from tools.build_distribution import ALLOWED_FILES, SYNTHETIC_PDF, build_distribution


@pytest.fixture
def package_source(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    for name in ALLOWED_FILES:
        path = root.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4\nsynthetic fixture\n" if name == SYNTHETIC_PDF else b"fixture\n")
    return root


def test_distribution_excludes_local_state_and_unexpected_files(package_source):
    unwanted = (
        "config.local.json", "config.private.json", "secrets.txt",
        ".azure/config.json", ".git/config", ".venv/site.py", "README-original.md",
        "support/private_settings.py", "app/private.py", "infra/local.parameters.json",
        "data/attachments/extra.pdf", "tests/technical/test_private.py",
        "tools/private.py", "plans/review.md", "reports/evaluation.json",
        "app/__pycache__/main.pyc", "demo.log", "deck.pptx",
    )
    for name in unwanted:
        path = package_source.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("private sentinel", encoding="utf-8")
    archive = build_distribution(package_source, package_source.parent / "release.zip")
    with zipfile.ZipFile(archive) as release:
        assert release.namelist() == sorted(ALLOWED_FILES)
        assert not set(unwanted).intersection(release.namelist())
        assert all(b"private sentinel" not in release.read(name) for name in release.namelist())


@pytest.mark.parametrize("relative", ["README.md", "support"])
def test_distribution_rejects_symlink_sources(package_source, relative):
    path = package_source / relative
    target = package_source.parent / ("external-file" if path.is_file() else "external-dir")
    is_directory = path.is_dir()
    path.rename(target)
    try:
        path.symlink_to(target, target_is_directory=is_directory)
    except OSError:
        pytest.skip("This OS/account cannot create symbolic links")
    with pytest.raises(ValueError, match="Links and reparse"):
        build_distribution(package_source, package_source.parent / "release.zip")


def test_distribution_rejects_output_symlink(package_source):
    target = package_source / "README.md"
    output = package_source.parent / "release.zip"
    try:
        output.symlink_to(target)
    except OSError:
        pytest.skip("This OS/account cannot create symbolic links")
    with pytest.raises(ValueError, match="Links and reparse"):
        build_distribution(package_source, output)
    assert target.read_bytes() == b"fixture\n"


@pytest.mark.parametrize("relative", [".", "support", "README.md"])
def test_distribution_rejects_reported_links_without_os_privileges(
        package_source, monkeypatch, relative):
    marked = package_source / relative
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink",
                        lambda self: self == marked or original(self))
    with pytest.raises(ValueError, match="Links and reparse"):
        build_distribution(package_source, package_source.parent / "release.zip")


def test_distribution_rejects_windows_reparse_points(package_source, monkeypatch):
    import tools.build_distribution as packager

    original = Path.lstat
    marked = package_source / "README.md"

    def lstat(path, *args, **kwargs):
        result = original(path, *args, **kwargs)
        if path == marked:
            return SimpleNamespace(st_mode=result.st_mode, st_file_attributes=1024)
        return result

    monkeypatch.setattr(packager.stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024, raising=False)
    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="Links and reparse"):
        build_distribution(package_source, package_source.parent / "release.zip")


@pytest.mark.parametrize("relative", ["README.md", "new-release.zip", "app/main.py"])
def test_distribution_never_writes_inside_source(package_source, relative):
    before = (package_source / "README.md").read_bytes()
    with pytest.raises(ValueError, match="outside the source"):
        build_distribution(package_source, package_source / relative)
    assert (package_source / "README.md").read_bytes() == before


def test_distribution_refuses_existing_output_and_missing_input(package_source):
    output = package_source.parent / "release.zip"
    output.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        build_distribution(package_source, output)
    assert output.read_bytes() == b"keep"
    output.unlink()
    (package_source / "README.md").unlink()
    with pytest.raises(FileNotFoundError):
        build_distribution(package_source, output)
    assert not output.exists()


def test_distribution_is_reproducible(package_source):
    first = build_distribution(package_source, package_source.parent / "first.zip")
    (package_source / "README.md").touch()
    second = build_distribution(package_source, package_source.parent / "second.zip")
    assert first.read_bytes() == second.read_bytes()


@pytest.mark.parametrize("relative,body", [
    ("README.md", b"unexpected\x00binary"),
    ("README.md", b"\xffinvalid UTF-8"),
    (SYNTHETIC_PDF, b"not a PDF"),
])
def test_distribution_rejects_unexpected_binary_content(package_source, relative, body):
    package_source.joinpath(*relative.split("/")).write_bytes(body)
    output = package_source.parent / "release.zip"
    with pytest.raises((ValueError, UnicodeDecodeError)):
        build_distribution(package_source, output)
    assert not output.exists()
