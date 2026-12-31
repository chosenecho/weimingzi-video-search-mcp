"""Build the local MCP index from the public polished baseline."""
import argparse
import hashlib
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

from build_index import INDEX, build


TAG = "polished-base-2017.12.14-2026.11.26"
URL = f"https://github.com/chosenecho/weimingzi_archive/releases/download/{TAG}"
# Pin the public archives, including the source database used for per-file hashes.
ASSETS = {
    "polished-meta-db.tar.gz": "2d545b2ab5aff5b641303eebba2198137d015614933e3468718b7bac0af7425a",
    "polished-bili_23191782-md.tar.gz": "887a41fb7150c8e6b5a387f610509ee33b87692580481ebb2a8b43f3058875f5",
    "polished-yt_wujixuanshi-md.tar.gz": "6a45afb9785c3777c9744a31c6daf6ec5599aaa607a53191ab6b8bda64ebe187",
}


def restore(archive, root, digest):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {archive.name}")
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = (root / member.name).resolve()
            if (not member.isfile() or not path.is_relative_to(root / "data")
                    or (path.suffix != ".md" and path != root / "data/db/polished.db")):
                raise ValueError(f"Unexpected archive entry: {member.name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)


def install(assets=None, output=INDEX):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        root = Path(folder).resolve()
        for name, digest in ASSETS.items():
            print(f"{'下载并校验' if assets is None else '读取并校验'} {name}", flush=True)
            archive = root / name
            if assets is None:
                with urlopen(f"{URL}/{name}", timeout=120) as response, archive.open("xb") as f:
                    shutil.copyfileobj(response, f)
            else:
                shutil.copyfile(assets / name, archive)
            restore(archive, root, digest)
        print("正在生成本地索引，请稍候……", flush=True)
        return build(root, output)


def main():
    parser = argparse.ArgumentParser(description="构建服务端校对稿索引")
    parser.add_argument("--assets", type=Path, help="存放三个原始压缩包的离线目录")
    parser.add_argument("--rebuild", action="store_true", help="重新下载并构建索引")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("请安装 Python 3.10 或更高版本。")
    if INDEX.is_file() and not args.rebuild and args.assets is None:
        print("已找到本地索引，跳过下载。")
    else:
        videos, paragraphs = install(args.assets)
        print(f"已收录 {videos:,} 个视频或分集、{paragraphs:,} 段文字。")
    print(INDEX)


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, tarfile.TarError) as exc:
        print(f"安装未完成：{exc}", file=sys.stderr)
        if "fts5" in str(exc).lower():
            sys.exit("请换用带 SQLite FTS5 的 Python 3.10+。")
        if isinstance(exc, PermissionError):
            sys.exit("请关闭检索服务，确认安装目录可写后重试。")
        sys.exit("请核对网络或离线附件。")
