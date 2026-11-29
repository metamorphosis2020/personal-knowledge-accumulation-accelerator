"""Check the Git index or reachable history for private files and deployment data."""
import argparse
import ipaddress
import re
import subprocess
import sys

PUBLIC_PATH = re.compile(
    r"(?:\.gitignore|\.dockerignore|\.githooks/pre-commit|\.github/(?:dependabot\.yml|(?:workflows|ISSUE_TEMPLATE)/[\w-]+\.yml)"
    r"|Dockerfile|compose(?:\.codex)?\.yaml|(?:README|CONTRIBUTING|SECURITY|CODE_OF_CONDUCT|THIRD_PARTY_NOTICES)\.md|LICENSE|requirements\.txt"
    r"|app/[\w-]+\.py|app/static/[\w-]+\.css|app/templates/[\w-]+\.html"
    r"|docs/(?:deployment|usage)\.md|frontend/(?:[\w-]+\.m?js|package(?:-lock)?\.json)"
    r"|integrations/codex/(?:bridge\.py|graph\.json|response\.json)"
    r"|migrations/\d{3}_[\w-]+\.sql|(?:scripts|tests)/[\w-]+\.py)"
)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f:]*:[0-9A-Fa-f:]*:[0-9A-Fa-f:]*(?![\w:])")
PERSONAL_PATH = re.compile(r"(?:/(?:home|Users)/[^/\s]+/|[A-Za-z]:\\Users\\)", re.I)
PRIVATE_NETWORK = re.compile(r"\bsocks[45]h?://|\b[a-z0-9.-]+\.ts\." + r"net\b|" + "tail" + "scale", re.I)
CREDENTIAL = re.compile(
    r"sk-[A-Za-z0-9_-]{20,}|(?:gh[pousr]_|github_pat_|tskey-)[A-Za-z0-9_-]{16,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|https?://[^\s/:]+:[^\s/@]+@"
)


def git(*arguments):
    return subprocess.check_output(["git", *arguments])


def index_entries():
    for item in git("ls-files", "--stage", "-z").split(b"\0"):
        if item:
            metadata, filename = item.split(b"\t", 1)
            mode, blob, stage = metadata.decode().split()
            yield filename.decode(), mode if stage == "0" else "unmerged", blob


def tree_entries(revision):
    for item in git("ls-tree", "-rz", "--full-tree", revision).split(b"\0"):
        if item:
            metadata, filename = item.split(b"\t", 1)
            mode, _kind, blob = metadata.decode().split()
            yield filename.decode(), mode, blob


def reason(filename, mode, blob):
    if not PUBLIC_PATH.fullmatch(filename) or mode not in {"100644", "100755"}:
        return "file path or type is outside the release allowlist"
    data = git("cat-file", "blob", blob)
    if len(data) > 2_000_000 or b"\0" in data:
        return "binary or oversized file"
    try:
        contents = data.decode("utf-8")
    except UnicodeDecodeError:
        return "file is not UTF-8 text"
    return content_reason(contents)


def content_reason(contents):
    if PERSONAL_PATH.search(contents) or PRIVATE_NETWORK.search(contents):
        return "private deployment reference"
    if CREDENTIAL.search(contents):
        return "possible credential"
    for address in IPV4.findall(contents) + IPV6.findall(contents):
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if not parsed.is_loopback and not parsed.is_unspecified:
            return "non-loopback IP address"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true", help="Check every reachable Git tree instead of the index")
    arguments = parser.parse_args()
    failures = []
    if arguments.history:
        revisions = git("rev-list", "--all").decode().splitlines()
        if not revisions:
            parser.exit(1, "No committed history to verify.\n")
        entries = {entry for commit in revisions for entry in tree_entries(commit)}
        for commit in revisions:
            failure = content_reason(git("cat-file", "commit", commit).decode("utf-8", errors="replace"))
            if failure:
                failures.append(f"commit {commit[:12]}: {failure}")
    else:
        entries = set(index_entries())
    for name, mode, blob in sorted(entries):
        failure = reason(name, mode, blob)
        if failure:
            failures.append(f"{name!a}: {failure}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"Release guard checked {len(entries)} file versions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
