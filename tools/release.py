r"""一条命令发版：bump 版本 → 打三个包 → 传 GitHub Release → 更新版本清单。

用法：
    .venv\Scripts\python.exe tools\release.py                 # 补丁位 +1（1.1 → 1.2）
    .venv\Scripts\python.exe tools\release.py --version 1.3
    .venv\Scripts\python.exe tools\release.py --notes "修了 4K 屏全屏判据" --dry-run

产物（deploy/ 下）：
    DeskPet-<ver>-delta.zip     只含相对上一个 tag 变化的文件（给已装旧版的用户）
    DeskPet-<ver>-code.zip      全部主代码 + assets（跨版本 / 增量包对不上时用）
    DeskPet-<ver>-portable.zip  含 Python 运行时与 Filee 的完整包（新用户 / 网盘）

传完 Release 才写 update/manifest.json 并推送 —— 清单先上会指向不存在的附件。
客户端读清单走 jsDelivr / ghfast 等国内可达的路径，见 petbot/update.py。

上传大文件必须**直连**：代理传几十 MB 以上会被掐断（wsasend 连接被强制关闭）。
所以调用 gh 时临时清掉 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY。

发完还要手动做一件事：把 -portable.zip 传到夸克网盘（promo 站下载按钮指向那里）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "deploy"
GH = DIST / ".cache" / "bin" / "gh.exe"
REPO = "yujakkki/DeskPet"
PAN = "https://pan.quark.cn/s/50e9ee2644c9?pwd=PKvk"
# 增量包放仓库里，走 jsDelivr / GitHub raw 镜像；Release 资产在部分网络下
# 下不动（2026-12-12 用户实机失败），仓库文件更稳。
REPO_MIRRORS = [
    # 原始文件镜像排前面：jsDelivr 的 @master 会盯住旧提交最长 12 小时，
    # 增量包刚发时它那边还 404，放最后只当兜底（2026-12-12 实机踩过）。
    f"https://ghproxy.net/https://raw.githubusercontent.com/{REPO}/master/",
    f"https://ghfast.top/https://raw.githubusercontent.com/{REPO}/master/",
    f"https://cdn.jsdelivr.net/gh/{REPO}@master/",
]
MIRRORS = REPO_MIRRORS + ["https://ghfast.top/", "https://ghproxy.net/"]

# 更新包覆盖的范围：与 petbot/updater.py 的白名单对齐，不含 python/ 与 vendor/
PACK_PATHS = ("petbot", "assets", "run.py", "cli.py", "README.md",
              "config/settings.default.json")
# 只进仓库、不进更新包的开发文件
EXTRA_TRACKED = ("tools/release.py", "tools/README.md",
                 "tools/preview_settings.py", ".gitignore")


def git(*args: str) -> str:
    # 本机 git 配了 http.proxy（127.0.0.1:10808），代理没开时推不上去。
    # 这里显式清空（-c 优先于全局配置），并清掉代理环境变量。
    out = subprocess.run(["git", "-c", "http.proxy=", "-c", "https.proxy=", *args],
                         cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=no_proxy_env())
    if out.returncode != 0:
        sys.exit(f"git {' '.join(args)} 失败：{out.stderr.strip()}")
    return out.stdout.strip()


def no_proxy_env() -> dict:
    env = dict(os.environ)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    return env


def gh_bin() -> str:
    path = GH if GH.is_file() else None
    if path:
        return str(path)
    found = shutil.which("gh")
    if not found:
        sys.exit("找不到 gh：把 github cli 放进 deploy/.cache/bin/ 或加进 PATH")
    return found


# ------------------------------------------------------------------ 版本
def read_version() -> str:
    init = (ROOT / "petbot" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    if not m:
        sys.exit("读不到 petbot/__init__.py 的 __version__")
    return m.group(1)


def write_version(new: str) -> None:
    init = ROOT / "petbot" / "__init__.py"
    text = init.read_text(encoding="utf-8")
    init.write_text(re.sub(r'(__version__\s*=\s*")[^"]+(")',
                           rf"\g<1>{new}\g<2>", text), encoding="utf-8")


def bump(version: str, part: str = "patch") -> str:
    nums = [int(x) for x in re.findall(r"\d+", version)[:3]]
    while len(nums) < 3:
        nums.append(0)
    if part == "major":
        nums = [nums[0] + 1, 0, 0]
    elif part == "minor":
        nums = [nums[0], nums[1] + 1, 0]
    else:
        nums[2] += 1
    return ".".join(str(n) for n in nums)


def last_tag() -> str:
    tags = [t for t in git("tag", "--sort=-v:refname").splitlines() if t.strip()]
    return tags[0] if tags else ""


# ------------------------------------------------------------------ 打包
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tracked_files() -> list[str]:
    out = git("ls-files", "--cached", "--others", "--exclude-standard",
              "--", *PACK_PATHS)
    return [p for p in out.splitlines() if p and (ROOT / p).is_file()]


def changed_since(tag: str) -> tuple[list[str], list[str]]:
    """返回 (要更新的文件, 要删除的文件)，全部是相对 ROOT 的路径。"""
    if not tag:
        return tracked_files(), []
    out = git("diff", "--name-status", tag, "--", *PACK_PATHS)
    files: list[str] = []
    deletes: list[str] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0], parts[-1]
        if status.startswith("D"):
            deletes.append(path)
        elif (ROOT / path).is_file():
            files.append(path)
    extra = git("ls-files", "--others", "--exclude-standard", "--", *PACK_PATHS)
    files += [p for p in extra.splitlines() if p and (ROOT / p).is_file()]
    return files, deletes


def make_zip(files: list[str], out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in sorted(set(files)):
            src = ROOT / rel
            if src.is_file():
                zf.write(src, rel)
    return out


def make_portable() -> Path:
    print("打便携包（含 Python 与 Filee，几分钟）…")
    subprocess.run([sys.executable, str(ROOT / "tools" / "make_portable.py")],
                   cwd=ROOT, check=True)
    out = DIST / f"DeskPet-{read_version()}-portable.zip"
    if not out.is_file():
        sys.exit(f"便携包没打出来：{out}")
    return out


# ------------------------------------------------------------------ 发布
def ensure_release(tag: str, notes: str) -> None:
    gh = gh_bin()
    view = subprocess.run([gh, "release", "view", tag, "--repo", REPO],
                          capture_output=True, env=no_proxy_env(), text=True)
    if view.returncode == 0:
        return
    subprocess.run([gh, "release", "create", tag, "--repo", REPO,
                    "--title", tag, "--notes", notes],
                   cwd=ROOT, check=True, env=no_proxy_env())


def upload(tag: str, files: list[Path], tries: int = 3) -> None:
    gh = gh_bin()
    for i in range(1, tries + 1):
        print(f"上传 {len(files)} 个附件（第 {i} 次）…")
        proc = subprocess.run([gh, "release", "upload", tag, *map(str, files),
                               "--repo", REPO, "--clobber"],
                              cwd=ROOT, env=no_proxy_env())
        if proc.returncode == 0:
            return
        print("上传失败，10 秒后重试（大文件走代理必断，检查是否直连）")
        time.sleep(10)
    sys.exit("附件上传失败")


def asset_url(tag: str, name: str) -> str:
    return f"https://github.com/{REPO}/releases/download/{tag}/{name}"


def write_manifest(version: str, tag: str, base: str, notes: str,
                   delta: Path | None, delta_deletes: list[str],
                   code: Path) -> Path:
    packs: list[dict] = []
    if delta is not None:
        # 增量包同时放进仓库（update/packs/），清单用相对路径；
        # 客户端的 mirrors 会拼出 jsDelivr / ghfast raw 地址。
        pack_dir = ROOT / "update" / "packs"
        pack_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(delta, pack_dir / delta.name)
        packs.append({
            "kind": "delta", "base": base,
            "url": (Path("update") / "packs" / delta.name).as_posix(),
            "size": delta.stat().st_size, "sha256": sha256_of(delta),
            "deletes": delta_deletes,
        })
    packs.append({
        "kind": "code",
        "url": asset_url(tag, code.name),
        "size": code.stat().st_size, "sha256": sha256_of(code),
    })
    data = {
        "version": version,
        "released": time.strftime("%Y-%m-%d"),
        "notes": notes,
        "page": f"https://github.com/{REPO}/releases/tag/{tag}",
        "pan": PAN,
        "mirrors": MIRRORS,
        "packs": packs,
    }
    out = ROOT / "update" / "manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="DeskPet 发版")
    ap.add_argument("--version", help="指定新版本号，默认补丁位 +1")
    ap.add_argument("--part", choices=("patch", "minor", "major"), default="patch")
    ap.add_argument("--notes", default="", help="Release 说明")
    ap.add_argument("--dry-run", action="store_true", help="只打包，不提交/上传")
    args = ap.parse_args()

    try:                                  # 远端可能比本地多 tag，先对齐再算增量
        git("fetch", "--tags", "--quiet")
    except SystemExit:
        print("拉取远端 tag 失败，用本地 tag 继续")
    prev = last_tag()
    old = read_version()
    new = args.version or bump(old, args.part)
    tag = f"v{new}"
    notes = args.notes or f"DeskPet {new}"
    print(f"{old} → {new}（上一个 tag：{prev or '无'}）")
    if tag in git("tag", "-l", tag).splitlines():
        sys.exit(f"{tag} 已存在：先删本地 tag（git tag -d {tag}）或换个版本号")
    write_version(new)
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = re.sub(r"DeskPet-\d+(?:\.\d+)+\.zip", f"DeskPet-{new}.zip", text)
    readme.write_text(text, encoding="utf-8")

    changed, deletes = changed_since(prev)
    delta = None
    if prev and changed:
        delta = make_zip(changed, DIST / f"DeskPet-{new}-delta.zip")
    code = make_zip(tracked_files(), DIST / f"DeskPet-{new}-code.zip")
    portable = make_portable()
    portable_named = DIST / f"DeskPet-{new}.zip"
    shutil.copy2(portable, portable_named)

    if args.dry_run:
        for p in (delta, code, portable_named):
            if p is not None:
                print(f"{p.name}  {p.stat().st_size / 1e6:.1f} MB")
        print("dry-run：未提交、未上传、未写清单")
        return 0

    extra = [p for p in EXTRA_TRACKED if (ROOT / p).is_file()]
    git("add", *PACK_PATHS, *extra)
    git("commit", "-m", f"chore: 发布 {tag}")
    git("tag", tag)
    git("push", "origin", "HEAD")
    git("push", "origin", f"refs/tags/{tag}")

    ensure_release(tag, notes)
    files = [portable_named, code] + ([delta] if delta is not None else [])
    upload(tag, files)

    manifest = write_manifest(new, tag, prev.lstrip("vV"), notes,
                              delta, deletes, code)

    # 再给 1.2.3 这种跳过好几个版本的用户留一条 delta，避免只能下 20MB code 包。
    old_tag = "v1.2.3"
    tags = git("tag", "-l", old_tag).splitlines()
    if old_tag != prev and old_tag in tags:
        old_files, old_dels = changed_since(old_tag)
        old_delta = make_zip(old_files, DIST / f"DeskPet-{new}-delta-{old_tag.lstrip('v')}.zip")
        pack_dir = ROOT / "update" / "packs"
        pack_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old_delta, pack_dir / old_delta.name)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["packs"].insert(0, {
            "kind": "delta", "base": old_tag.lstrip("vV"),
            "url": (Path("update") / "packs" / old_delta.name).as_posix(),
            "size": old_delta.stat().st_size, "sha256": sha256_of(old_delta),
            "deletes": old_dels,
        })
        manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")

    git("add", "update/manifest.json", "update/packs")
    git("commit", "-m", f"chore: 更新清单 {tag}")
    git("push", "origin", "HEAD")

    print(f"\n发版完成 {tag}")
    for name in (m.name for m in (delta, code, portable_named) if m is not None):
        print(f"  {name}")
    print(f"清单：{manifest.relative_to(ROOT)}")
    print("还差一步：把 DeskPet-%s.zip 传到夸克网盘（promo 站下载按钮指向那里）" % new)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
