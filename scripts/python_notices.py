"""Collect license texts bundled in the Python distributions in the runtime image."""
from importlib.metadata import distributions
from pathlib import Path
import re
import sys

LICENSE_FILE = re.compile(r"^(license|licence|copying|notice)([._-].*)?$", re.I)


def main(output):
    packages = sorted(distributions(), key=lambda dist: dist.metadata["Name"].casefold())
    with output.open("w", encoding="utf-8") as stream:
        for package in packages:
            metadata = package.metadata
            license_name = metadata.get("License-Expression") or metadata.get("License") or "See upstream license"
            stream.write(f"{metadata['Name']} {package.version}\n{license_name.strip()}\n")
            for entry in package.files or ():
                if ".dist-info" in str(entry) and LICENSE_FILE.fullmatch(entry.name):
                    with entry.locate().open(encoding="utf-8", errors="replace") as notice:
                        stream.write(f"\n{entry.name}\n{notice.read()}\n")
            stream.write("\n" + "-" * 72 + "\n\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
