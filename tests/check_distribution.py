"""Fail release validation when a built archive contains the tests directory."""
from pathlib import Path, PurePosixPath
import sys
import tarfile
import zipfile


def check_distribution(directory: Path) -> None:
    wheels = sorted(directory.glob("*.whl"))
    sdists = sorted(directory.glob("*.tar.gz"))
    if not wheels or not sdists:
        raise SystemExit("Expected both a wheel and a source distribution.")

    for archive in [*wheels, *sdists]:
        if archive.suffix == ".whl":
            with zipfile.ZipFile(archive) as wheel:
                names = wheel.namelist()
        else:
            with tarfile.open(archive, "r:gz") as sdist:
                names = sdist.getnames()

        leaked = [
            name for name in names
            if "tests" in (part.casefold() for part in PurePosixPath(name).parts)
        ]
        if leaked:
            raise SystemExit(f"{archive.name} contains tests: {leaked}")
        print(f"{archive.name}: no tests directory included")


if __name__ == "__main__":
    check_distribution(Path(sys.argv[1] if len(sys.argv) > 1 else "dist"))
