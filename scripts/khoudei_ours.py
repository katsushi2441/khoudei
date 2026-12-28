#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""khoudei の当社の作業場だけで使う部分（配布 ZIP には入れない）。scripts/build_db.py が読む（無ければ飛ばす）。"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ── 同じ法人の就労支援・グループホーム（kshuro・kghome の SQLite から）──────────
# 18歳で放課後等デイを使えなくなったあとの通い先・住まいを、同じ法人と近くで探せるようにする。
# **kshuro・kghome の番号はあちらの SQLite のもの。** あちらを作り直したら、こちらも作り直す。
OTHERS = {"kshuro": Path(os.environ.get("KSHURO_DB", ROOT.parent / "kshuro/php/kshuro_data/kshuro.sqlite")),
          "kghome": Path(os.environ.get("KGHOME_DB", ROOT.parent / "kghome/php/kghome_data/kghome.sqlite"))}


def build_others(conn) -> int:
    conn.executescript("""DROP TABLE IF EXISTS others;
    CREATE TABLE others (navi TEXT NOT NULL, oid INTEGER NOT NULL, kind TEXT, name TEXT, corp TEXT, corp_no TEXT,
      pref TEXT, city TEXT, addr TEXT, lat REAL, lon REAL, capacity INTEGER, geo_rough INTEGER DEFAULT 0);
    CREATE INDEX others_corp ON others(corp_no);
    CREATE INDEX others_geo ON others(lat, lon);""")
    n = 0
    for navi, path in OTHERS.items():
        if not path.exists():
            print(f"  ! {navi} の SQLite が無い（{path}）。同じ法人の欄は出ない")
            continue
        c = sqlite3.connect(path)
        rows = c.execute("SELECT id, kind, name, corp, corp_no, pref, city, addr, lat, lon, capacity FROM offices").fetchall()
        c.close()
        conn.executemany("INSERT INTO others VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)", [(navi, *r) for r in rows])
        n += len(rows)
    return n
