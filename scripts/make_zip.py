#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配布ZIP（kappstore 同梱物）を作る（kkaigo/scripts/make_zip.py と同じ作り）。

  /usr/bin/python3 scripts/make_zip.py

**同梱の LICENSE と README は必ずこのプロジェクトのもの（php/ の配布用）を入れる。**
他製品からコピーしたまま末尾の注意書きが別製品になっていた前例がある（kgakudo）。
最後に中身を並べて、製品名が混ざっていないか目で確かめられるように出力する。
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP = "kurage-houkago-dayservice-navi"
OUT = ROOT / "outputs" / f"{TOP}.zip"

FILES = [
    (ROOT / "php" / "LICENSE", "LICENSE"),
    (ROOT / "php" / "README.md", "README.md"),
    (ROOT / "php" / "khoudei.php", "khoudei.php"),
    (ROOT / "outputs" / "khoudei_bundle.sqlite", "khoudei_data/khoudei.sqlite"),   # bundle_db() が作る
    (ROOT / "php" / "khoudei_data" / ".htaccess", "khoudei_data/.htaccess"),
    (ROOT / "outputs" / "khoudei_ogp.png", "images/ogp/khoudei.png"),
    (ROOT / "scripts" / "fetch_sfk.py", "scripts/fetch_sfk.py"),
    (ROOT / "scripts" / "build_db.py", "scripts/build_db.py"),
    (ROOT / "data" / "closed.json", "data/closed.json"),
    # 事業所ページの番号の表。無いと build_db.py で作り直したときに番号が同梱のデータとずれる（2026-12-29）
    (ROOT / "data" / "office_ids.tsv", "data/office_ids.tsv"),
]

# 別製品の文面が混ざっていないか（テキストだけ検査する）
BAD = ("kkaigo", "kshuro", "kghome", "介護事業所ナビ", "就労継続支援", "土砂災害", "障害者グループホーム", "共同生活援助")


def bundle_db() -> None:
    """配布用の SQLite。others 表（当社のほかのナビの番号へのリンクの材料）を外す。配布版の画面はこの表を使わない。"""
    src = ROOT / "php" / "khoudei_data" / "khoudei.sqlite"
    dst = ROOT / "outputs" / "khoudei_bundle.sqlite"
    if not src.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    c = sqlite3.connect(str(dst))
    c.execute("DROP TABLE IF EXISTS others")
    c.commit(); c.execute("VACUUM"); c.close()


def main() -> int:
    bundle_db()
    for src, _ in FILES:
        if not src.exists():
            print(f"! {src} が無い", file=sys.stderr)
            return 1
    ng = 0
    for src, dst in FILES:
        if src.suffix in (".md", ".py", ".php") or src.name == "LICENSE":
            text = src.read_text(encoding="utf-8", errors="replace")
            hit = [w for w in BAD if w in text]
            if hit:
                print(f"! {dst} に別製品の語: {hit}", file=sys.stderr)
                ng += 1
    if ng:
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for src, dst in FILES:
            z.write(src, f"{TOP}/{dst}")
    with zipfile.ZipFile(OUT) as z:
        for i in z.infolist():
            print(f"  {i.file_size:>11,}  {i.filename}")
    print(f"→ {OUT} ({OUT.stat().st_size/1048576:.1f}MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
