"""Local workflow replay for ordered native build jobs and package archives."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

PRODUCER = "gstreamer1-plugins-base"
CONSUMER = "gstreamer1-plugins-bad-free"


def group_native_rows(rows, available):
    """Replace each release's selected GStreamer pair with one ordered job."""
    paired_releases = set()
    grouped = []
    for row in rows:
        if row["package"] not in (PRODUCER, CONSUMER):
            grouped.append(row)
            continue
        if not {PRODUCER, CONSUMER} <= available:
            raise ValueError("GStreamer native build pair is incomplete")
        release = row["release"]
        if release not in paired_releases:
            grouped.append({"release": release, "package": CONSUMER, "producer": PRODUCER})
            paired_releases.add(release)
    return grouped


def rpm_receipt(source, package, fedora):
    receipt = source / "manifests" / f"{package}.json"
    data = json.loads(receipt.read_text())
    if (data.get("package") != package or data.get("fedora", 44) != fedora
            or data.get("succeeded") is not True or data.get("architecture") != "aarch64"):
        raise ValueError(f"{package}: unexpected build receipt")
    artifacts = []
    for record in data["artifacts"]:
        filename = record["filename"]
        if Path(filename).name != filename or not filename.endswith(".rpm"):
            raise ValueError(f"{package}: invalid RPM name")
        kind = "srpms" if filename.endswith((".src.rpm", ".nosrc.rpm")) else "rpms"
        path = source / kind / filename
        if path.is_symlink() or not path.is_file() or path.stat().st_size != record["bytes"]:
            raise ValueError(f"{package}: missing or changed RPM {filename}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != record["sha256"]:
            raise ValueError(f"{package}: RPM digest mismatch {filename}")
        artifacts.append(path)
    if {path.parent.name for path in artifacts} != {"rpms", "srpms"}:
        raise ValueError(f"{package}: binary and source RPMs are required")
    return receipt, artifacts


def split_uploads(source, destination, packages, fedora):
    """Validate both receipts, then stage each archive at its canonical root."""
    files = {package: rpm_receipt(source, package, fedora) for package in packages}
    listed = Counter(path for _, rpm_files in files.values() for path in rpm_files)
    actual = {path for kind in ("rpms", "srpms") for path in (source / kind).glob("*.rpm")}
    if actual != listed.keys() or any(count != 1 for count in listed.values()):
        raise ValueError("RPM receipts must cover the working inventory exactly once")
    if destination.exists():
        raise FileExistsError(destination)
    prefix = "rpm-" if fedora == 44 else "rpm-f45-"
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        tree = Path(temporary) / "uploads"
        for package, (receipt, artifacts) in files.items():
            for path in (receipt, *artifacts):
                staged = tree / (prefix + package) / "out" / path.relative_to(source)
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, staged)
        tree.rename(destination)


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    split_uploads(root, root / "paired", (PRODUCER, CONSUMER), int(sys.argv[2]))
