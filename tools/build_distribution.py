"""Build a deterministic source ZIP from an explicit, reviewed file allowlist."""

import argparse
from pathlib import Path
import stat
import zipfile


ALLOWED_FILES = (
    ".gitignore",
    "README.md",
    "azure.yaml",
    "config.example.json",
    "requirements.txt",
    "requirements-dev.txt",
    "app/__init__.py",
    "app/index.html",
    "app/main.py",
    "app/query.py",
    "support/__init__.py",
    "support/azure_context.py",
    "support/azure_http.py",
    "support/start_demo.py",
    "demo/__init__.py",
    "demo/configure_search.py",
    "demo/evaluate_search.py",
    "demo/normalize_archive.py",
    "demo/search_schema.py",
    "infra/main.bicep",
    "infra/main.parameters.json",
    "infra/modules/resources.bicep",
    "data/relevance-cases.json",
    "data/synthetic-archive.xml",
    "data/attachments/INV-1001.pdf",
    "tests/conftest.py",
    "tests/business/test_presenter_live.py",
    "tests/business/test_presenter_offline.py",
    "tests/business/test_record_search.py",
    "tests/technical/test_azure_setup.py",
    "tests/technical/test_configure_safety.py",
    "tests/technical/test_local_access.py",
    "tests/technical/test_normalize_archive.py",
    "tests/technical/test_portable_context.py",
    "tests/technical/test_portable_deployment.py",
    "tests/technical/test_query.py",
    "tests/technical/test_search_schema.py",
    "tests/technical/test_start_demo.py",
    "tests/technical/test_distribution.py",
    "tools/build_distribution.py",
)
SYNTHETIC_PDF = "data/attachments/INV-1001.pdf"


def _reject_links(path: Path) -> None:
    for candidate in (path, *path.parents):
        if candidate.is_symlink() or (
            candidate.exists()
            and getattr(candidate.lstat(), "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise ValueError(f"Links and reparse points are not allowed: {candidate}")


def build_distribution(source: Path, output: Path) -> Path:
    """Package only known regular sources; never overwrite existing files."""
    source = Path(source).absolute()
    output = Path(output).absolute()
    _reject_links(source)
    _reject_links(output)
    source = source.resolve(strict=True)
    output = output.resolve()
    if not source.is_dir():
        raise ValueError("Source must be a directory")
    if output == source or source in output.parents:
        raise ValueError("Output must be outside the source directory")
    if output.suffix.lower() != ".zip":
        raise ValueError("Output must have a .zip extension")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite: {output}")
    if not output.parent.is_dir():
        raise ValueError("Output directory must already exist")

    contents = []
    for name in sorted(ALLOWED_FILES):
        path = source.joinpath(*name.split("/"))
        _reject_links(path)
        resolved = path.resolve(strict=True)
        if source not in resolved.parents or not resolved.is_file():
            raise ValueError(f"Not a regular source file: {name}")
        if resolved.stat().st_size > 5 * 1024 * 1024:
            raise ValueError(f"Source file exceeds the demo size limit: {name}")
        body = resolved.read_bytes()
        if name == SYNTHETIC_PDF:
            if not body.startswith(b"%PDF-"):
                raise ValueError("Expected the synthetic PDF attachment")
        else:
            if b"\x00" in body:
                raise ValueError(f"Binary source is not allowed: {name}")
            body.decode("utf-8-sig")
        contents.append((name, body))

    # Exclusive creation also closes the check/create race for an existing output.
    with output.open("xb") as stream:
        try:
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=9) as archive:
                for name, body in contents:
                    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    info.compress_type = zipfile.ZIP_DEFLATED
                    archive.writestr(info, body, compresslevel=9)
        except BaseException:
            stream.close()
            output.unlink()
            raise
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build_distribution(args.source, args.output))


if __name__ == "__main__":
    main()
