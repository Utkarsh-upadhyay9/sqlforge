"""Download Spider and BIRD dev from their official links (both CC BY-SA 4.0; re-read the terms before publishing)."""

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

DATA = Path(__file__).parent.parent / "data"
SOURCES = {
    # Linked from https://yale-lily.github.io/spider
    "spider": "https://drive.usercontent.google.com/download?id=1403EGqzIDoHMdQF4c9Bkyl7dZLZ5Wt6J&export=download&confirm=t",
    # Linked from https://bird-bench.github.io
    "bird": "https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip",
}


def fetch(name: str) -> None:
    target = DATA / name
    if target.exists():
        print(f"{name}: already in {target}")
        return
    tmp = DATA / f"{name}.partial"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    archive = tmp / "archive.zip"
    print(f"{name}: downloading {SOURCES[name]}")
    with urllib.request.urlopen(SOURCES[name], timeout=60) as r, archive.open("wb") as f:
        shutil.copyfileobj(r, f)
    # BIRD nests its databases in a second zip.
    while zips := [p for p in tmp.rglob("*.zip") if "__MACOSX" not in p.parts]:
        for z in zips:
            with zipfile.ZipFile(z) as zf:
                zf.extractall(z.parent)
            z.unlink()
    shutil.rmtree(tmp / "__MACOSX", ignore_errors=True)
    tmp.rename(target)
    print(f"{name}: done")


if __name__ == "__main__":
    for name in sys.argv[1:] or SOURCES:
        fetch(name)
