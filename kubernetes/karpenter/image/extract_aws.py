"""Unpack only the pinned, pre-verified AWS CLI dist into a fresh directory."""
from pathlib import Path
import stat
import shutil
import zipfile


def unpack(archive, root):
    root.mkdir(mode=0o755)
    root = root.resolve()
    links = []
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            if not entry.filename.startswith("aws/dist/"):
                continue
            dest = root / entry.filename[len("aws/dist/"):]
            if not dest.resolve().is_relative_to(root) or ".." in dest.parts:
                raise ValueError("unsafe zip entry")
            mode = entry.external_attr >> 16
            if entry.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                links.append((dest, z.read(entry).decode()))
            else:
                with z.open(entry) as source, dest.open("xb") as target:
                    shutil.copyfileobj(source, target)
                dest.chmod(0o755 if mode & 0o111 else 0o644)
    for path, target in links:
        if Path(target).is_absolute() or not (path.parent / target).resolve().is_relative_to(root):
            raise ValueError("unsafe symlink")
        path.symlink_to(target)
    for path, _ in links:
        if not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("unsafe symlink chain")


if __name__ == "__main__":
    unpack("aws.zip", Path("dist"))
