#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WAM NET のオープンデータ CSV から、画面が読む SQLite を作る（障害児の通所支援）。

  /usr/bin/python3 scripts/build_db.py
  → php/khoudei_data/khoudei.sqlite

入力は scripts/fetch_sfk.py が /mnt/data/khoudei/raw に落とした ZIP。
扱うのは障害児の通所支援5種別（放課後等デイサービス・児童発達支援・保育所等訪問支援・
居宅訪問型児童発達支援・医療型児童発達支援）と、障害児相談支援。

CSV の文字コードは **UTF-8（BOM付き）**。cp932 でも decode 自体は通ってしまい、
列名が化けたまま動くので、BOM を見て決める（推測で cp932 を決め打ちしない）。

テーブルは3つ。
  offices … 最新時点の全事業所（画面の主役）。緯度経度は全件入っている。
  counts  … 時点 × 種別 × 市区町村 の公表件数（増減を数えるため）。
  gone    … 前に載っていて最新には載っていない事業所番号（最後に載った時点つき）。

**増減の言い方に気をつける。** 公表件数は 2021年11月から 2026年3月まで増えているが、これは事業所が 57% 増えたのではなく、
**自治体の登録が進んだぶんが混ざっている**。だから画面では
  - 全国の推移 = 「公表された件数」（事業所数とは言わない）
  - 市区町村の比較 = 「前の時点に載っていて、今の時点に載っていない事業所」
    （＝公表データから消えた。廃止と決めつけない）
と書き分ける。ここを混ぜると、廃止していない事業所を廃止したことにしてしまう。
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = Path(os.environ.get("KHOUDEI_RAW_DIR", "/mnt/data/khoudei/raw"))
OUT_DIR = ROOT / "php" / "khoudei_data"
OUT = OUT_DIR / "khoudei.sqlite"
KINDS = {"65": "放課後等デイサービス", "63": "児童発達支援", "67": "保育所等訪問支援",
         "66": "居宅訪問型児童発達支援", "64": "医療型児童発達支援", "70": "障害児相談支援"}
SRC_URL = "https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/"
ATTRIBUTION = "出典: 障害福祉サービス等情報公表システム（独立行政法人福祉医療機構 WAM NET）のオープンデータを加工して作成"

# 事業所名から「芯」を作る。同名の別事業所を切り分けるため（khokan と同じ考え方）。
STRIP = re.compile(
    r"(放課後等デイサービス事業所|放課後等デイサービス|児童発達支援センター|児童発達支援事業所"
    r"|児童発達支援|保育所等訪問支援事業所|保育所等訪問支援|居宅訪問型児童発達支援"
    r"|医療型児童発達支援|障害児相談支援事業所|障害児相談支援|多機能型事業所|多機能型"
    r"|指定障害福祉サービス事業所|障害福祉サービス事業所|事業所|教室|ルーム|株式会社|合同会社|有限会社|合資会社"
    r"|社会福祉法人|医療法人社団|医療法人財団|医療法人|一般社団法人|一般財団法人|公益社団法人|公益財団法人"
    r"|特定非営利活動法人|ＮＰＯ法人|NPO法人|生活協同組合)")
PUNCT = re.compile(r"[\s　・（）()「」『』\[\]【】〔〕\-－‐–—~〜～/／,，.．]")

PREFS = ("北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 "
         "神奈川県 新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 "
         "大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 "
         "福岡県 佐賀県 長崎県 熊本県 大分県 宮崎県 鹿児島県 沖縄県").split()


def read_csv(path: Path) -> list[dict]:
    with zipfile.ZipFile(path) as z:
        raw = z.read(z.namelist()[0])
    if raw[:3] == b"\xef\xbb\xbf":
        text = raw.decode("utf-8-sig")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp932", "replace")
    return list(csv.DictReader(io.StringIO(text)))


def name_core(name: str) -> str:
    return PUNCT.sub("", STRIP.sub("", name)).strip()


def split_pref(addr: str) -> tuple[str, str]:
    """事業所住所（市区町村）を 都道府県 と 市区町村 に割る。政令市は「市」まで＋区。"""
    for p in PREFS:
        if addr.startswith(p):
            return p, addr[len(p):]
    return "", addr


def city_key(city: str) -> str:
    """政令市・東京23区をまたいで数えるためのキー。名古屋市中区 → 名古屋市。"""
    m = re.match(r"^(.+?市)(.+区)$", city)
    return m.group(1) if m else city


def timepoints() -> list[str]:
    return sorted(d.name for d in RAW.iterdir() if d.is_dir() and re.fullmatch(r"\d{6}", d.name))


def schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    DROP TABLE IF EXISTS offices;
    CREATE TABLE offices (
      id INTEGER PRIMARY KEY,
      kind TEXT NOT NULL,              -- 放課後等デイサービス など
      office_no TEXT,                  -- 事業所番号（従たる事業所は同じ番号を共有する）
      name TEXT NOT NULL, name_kana TEXT, name_core TEXT,
      corp TEXT, corp_no TEXT, corp_url TEXT,
      pref TEXT, city TEXT, city_key TEXT, addr TEXT,
      tel TEXT, fax TEXT, url TEXT,
      lat REAL, lon REAL,
      capacity INTEGER,
      hours_weekday TEXT, hours_sat TEXT, hours_sun TEXT, hours_holiday TEXT,
      closed TEXT, note TEXT,
      designator TEXT, area_code TEXT,
      wd_end INTEGER,                  -- 平日の終わりの時刻（0時からの分）。地域の中での比較に使う
      sat_open INTEGER, hol_open INTEGER,
      geo_rough INTEGER DEFAULT 0);    -- 違う住所が3つ以上同じ座標に重なっている（区役所などの代表点）。距離を出さない
    CREATE INDEX offices_city ON offices(pref, city_key);
    CREATE INDEX offices_place ON offices(pref, city, addr);
    CREATE INDEX offices_kind ON offices(kind);
    CREATE INDEX offices_core ON offices(name_core);
    CREATE INDEX offices_geo ON offices(lat, lon);

    -- 時点ごとの公表件数。**事業所数ではなく「公表された件数」**として画面に出す。
    DROP TABLE IF EXISTS counts;
    CREATE TABLE counts (
      tp TEXT NOT NULL, kind TEXT NOT NULL,
      pref TEXT, city_key TEXT, n INTEGER NOT NULL);
    CREATE INDEX counts_city ON counts(pref, city_key, kind, tp);
    CREATE INDEX counts_tp ON counts(tp, kind);

    -- 前に公表されていて、最新時点には載っていない事業所番号。
    -- **廃止とは書かない。**「公表データから消えた」までしか分からない。
    DROP TABLE IF EXISTS gone;
    CREATE TABLE gone (
      kind TEXT NOT NULL, office_no TEXT, name TEXT,
      pref TEXT, city TEXT, city_key TEXT,
      capacity INTEGER,              -- 最後に公表されたときの定員。**働いていた人数ではない**
      last_tp TEXT NOT NULL);
    CREATE INDEX gone_city ON gone(pref, city_key);
    CREATE INDEX gone_tp ON gone(last_tp);

    DROP TABLE IF EXISTS meta;
    CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
    """)


def to_int(s: str):
    s = (s or "").strip()
    return int(s) if s.isdigit() else None



# 携帯電話の番号（070・080・090）は載せない（2026-12-01）。
# 公表データには事業所の電話として個人の携帯が入っていることがあり、元役員の個人の番号に
# 問い合わせの電話がかかっているという申し出があった。電話・FAX の欄は番号ごと消し、
# 住所・備考に書き込まれた番号はその部分だけ消す。全角数字・かっこ区切りも拾う。0800（フリーダイヤル）は携帯ではないので消さない。
MOBILE_RE = re.compile(r"(?<!\d)[0０][789７８９][0０]\D{0,2}[1-9１-９]\d{3}\D{0,2}\d{4}(?!\d)")
MOBILE_NOTE = "（携帯番号は掲載していません）"


def scrub_mobile(db) -> int:
    n = 0
    rows = db.execute("SELECT rowid, tel, fax, addr, note FROM offices").fetchall()
    for row in rows:
        rowid, vals = row[0], list(row[1:])
        new = []
        for i, v in enumerate(vals):
            if not isinstance(v, str) or not MOBILE_RE.search(v):
                new.append(v); continue
            if i < 2:
                v = MOBILE_RE.sub("", v).strip(" 　/／,、・")
            elif ['addr', 'note'][i - 2].startswith("addr"):
                v = MOBILE_RE.sub("", v).strip()
            else:
                v = MOBILE_RE.sub(MOBILE_NOTE, v)
                v = re.sub(r"[（(]\s*" + re.escape(MOBILE_NOTE) + r"\s*[）)]", MOBILE_NOTE, v)  # かっこの二重を防ぐ
            new.append(v)
        if new != vals:
            db.execute("UPDATE offices SET tel=?, fax=?, addr=?, note=? WHERE rowid=?", (*new, rowid))
            n += 1
    return n


# 廃止が自治体の公報・告示で確かめられた事業所（data/closed.json）。公表データは更新の間があくので、廃止が載るまで遅れる。
# 告示など公の資料で確かめたものだけを足す（申し出だけでは足さない）。offices から closed へ移すので、
# 一覧・検索・サイトマップから外れ、1件のページは「廃止されました」の画面になる（2026-12-28）。
# 1件の形: {"kind": "…", "office_no": "…", "closed_on": "2026-10-01", "source": "◯◯県告示第◯号（…）", "source_url": "https://…"}
CLOSED = Path(__file__).resolve().parent.parent / "data" / "closed.json"


def apply_closed(db) -> int:
    """meta の集計より前に呼ぶ（件数の表示も外したあとの数になる）"""
    db.execute("DROP TABLE IF EXISTS closed")
    db.execute("""CREATE TABLE closed (
      id INTEGER PRIMARY KEY, kind TEXT, name TEXT NOT NULL, corp TEXT, pref TEXT, city TEXT, city_key TEXT,
      lat REAL, lon REAL, closed_on TEXT NOT NULL, source TEXT NOT NULL, source_url TEXT)""")
    n = 0
    for c in json.loads(CLOSED.read_text(encoding="utf-8")) if CLOSED.exists() else []:
        hit = db.execute("INSERT INTO closed SELECT id,kind,name,corp,pref,city,city_key,lat,lon,?,?,? FROM offices WHERE kind=? AND office_no=?",
                         (c["closed_on"], c["source"], c.get("source_url", ""), c["kind"], c["office_no"])).rowcount
        if not hit:
            print(f"  closed.json の {c} は、いまの公表データに無い")
        db.execute("DELETE FROM offices WHERE kind=? AND office_no=?", (c["kind"], c["office_no"],))
        db.execute("DELETE FROM gone WHERE kind=? AND office_no=?", (c["kind"], c["office_no"]))   # 「理由は分からない」の一覧には入れない
        n += hit
    return n


import unicodedata

# ── 事業所ページの番号を固定する（2026-12-29）─────────────────────────
# 以前は INTEGER PRIMARY KEY の挿入順で番号が決まり、データを入れ替えるたびに /office/番号 が別の事業所を指していた
# （2026-12-19 の入れ替えで 56,258件のうち同じ事業所を指したのは14件）。Google に登録された URL が別の事業所になるので、
# 番号は data/office_ids.tsv に残して使い回す。一度使った番号は、事業所が消えても別の事業所に回さない。
# 最初は 12/19 より前の SQLite（Google が3か月見ていた番号）から作る。
IDMAP = ROOT / "data" / "office_ids.tsv"
ID_SEED = OUT_DIR / "khoudei.sqlite.bak_20261219"


def _nk(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s or ""))


def _nkl(s: str) -> str:
    """履歴の比べ方。全角・半角・空白・大文字小文字の違いは変化に数えない"""
    return _nk(s).lower()


def load_idmap() -> list[tuple[str, str, str, int]]:
    if IDMAP.exists():
        out = []
        for ln in IDMAP.read_text(encoding="utf-8").splitlines()[1:]:
            k, no, nm, i = ln.split("\t")
            out.append((k, no, nm, int(i)))
        return out
    if ID_SEED.exists():
        c = sqlite3.connect(ID_SEED)
        out = [(k, no or "", _nk(nm), int(i)) for i, k, no, nm in c.execute("SELECT id, kind, office_no, name FROM offices")]
        c.close()
        print(f"  番号の表を {ID_SEED.name} から作った（{len(out):,}件）")
        return out
    return []


def assign_ids(rows: list[dict], idmap: list[tuple[str, str, str, int]]) -> list[tuple[str, str, str, int]]:
    """rows に "id" を入れる。返り値は書き戻す番号の表（古いものも残す）。"""
    exact: dict[tuple[str, str, str], list[int]] = {}
    for k, no, nm, i in idmap:
        exact.setdefault((k, no, nm), []).append(i)
    by_no: dict[tuple[str, str], list[int]] = {}
    for k, no, nm, i in idmap:
        if no:
            by_no.setdefault((k, no), []).append(i)
    used: set[int] = set()
    nxt = max([i for *_, i in idmap] or [0]) + 1
    new_entries = []
    # 1回目: 名前まで一致するもの
    for r in rows:
        for i in exact.get((r["kind"], r["office_no"], _nk(r["name"])), []):
            if i not in used:
                r["id"] = i; used.add(i); break
    # 2回目: 名前が変わったもの（同じ種別・事業所番号の番号がまだ空いていれば使う）
    for r in rows:
        if "id" in r:
            continue
        cand = [i for i in by_no.get((r["kind"], r["office_no"]), []) if i not in used]
        if len(cand) == 1:
            r["id"] = cand[0]; used.add(cand[0])
            new_entries.append((r["kind"], r["office_no"], _nk(r["name"]), cand[0]))
    # 3回目: 新しい事業所
    for r in rows:
        if "id" not in r:
            r["id"] = nxt; used.add(nxt)
            new_entries.append((r["kind"], r["office_no"], _nk(r["name"]), nxt)); nxt += 1
    old_max = max([x for *_, x in idmap] or [0])
    n_new = sum(1 for e in new_entries if e[3] > old_max)
    print(f"  番号: 前と同じ {len(rows) - len(new_entries):,}・名前が変わって引き継いだ {len(new_entries) - n_new:,}・新しい事業所 {n_new:,}")
    return idmap + new_entries


def save_idmap(entries) -> None:
    IDMAP.parent.mkdir(parents=True, exist_ok=True)
    seen = set(); lines = ["kind\toffice_no\tname\tid"]
    for k, no, nm, i in entries:
        if (k, no, nm, i) in seen:
            continue
        seen.add((k, no, nm, i)); lines.append(f"{k}\t{no}\t{nm}\t{i}")
    IDMAP.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ── 時間帯 ─────────────────────────────────────────────
def norm_hours(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"[〜～~ー−–—‐]", "-", s)
    return re.sub(r"\s+", "", s)


def end_minutes(s: str):
    """「09:00-17:30」「10:00-12:00,13:00-18:00」の一番遅い終わりの時刻（分）。読めなければ None。"""
    ends = [int(h) * 60 + int(m) for h, m in re.findall(r"-(\d{1,2}):(\d{2})", norm_hours(s))]
    return max(ends) if ends else None


# ── 公表データでの履歴（11時点）──────────────────────────────
# 事業所番号は「従たる事業所」と共有されることがあるので、その時点・種別で番号が1件だけのときだけ追う。
# 公表された時点は開設日ではない（自治体の登録が遅れた分も混ざる）。画面でもそう書く。
HIST_FIELDS = (("name", "事業所の名前"), ("corp", "運営法人"), ("capacity", "定員"), ("hours", "平日の時間"))


def corp_norm(s: str) -> str:
    s = _nk(s)
    for a, b in (("(株)", "株式会社"), ("(有)", "有限会社"), ("(同)", "合同会社"), ("(福)", "社会福祉法人"), ("(特非)", "特定非営利活動法人")):
        s = s.replace(a, b)
    return s.lower()


def build_history(conn, tps) -> int:
    conn.executescript("""DROP TABLE IF EXISTS history;
    CREATE TABLE history (kind TEXT NOT NULL, office_no TEXT NOT NULL, first_tp TEXT NOT NULL, n_tp INTEGER NOT NULL,
      changes TEXT NOT NULL, PRIMARY KEY (kind, office_no));""")
    seq: dict[tuple[str, str], list] = {}
    shared: set[tuple[str, str]] = set()
    for tp in tps:
        for code, kind in KINDS.items():
            p = RAW / tp / f"{tp}_{code}.zip"
            if not p.exists():
                continue
            seen: dict[str, dict] = {}
            for r in read_csv(p):
                no = r["事業所番号"].strip()
                if not no:
                    continue
                if no in seen:
                    shared.add((kind, no)); continue
                seen[no] = r
            for no, r in seen.items():
                seq.setdefault((kind, no), []).append((tp, {
                    "name": (r["事業所の名称"].strip(), _nkl(r["事業所の名称"])),
                    "corp": (r["法人の名称"].strip(), corp_norm(r["法人の名称"])),
                    "capacity": (r["定員"].strip(), r["定員"].strip()),
                    "hours": (r["利用可能な時間帯（平日）"].strip(), norm_hours(r["利用可能な時間帯（平日）"])),
                }))
    n = 0
    for kind, no in conn.execute("SELECT DISTINCT kind, office_no FROM offices WHERE office_no <> ''").fetchall():
        if (kind, no) in shared or (kind, no) not in seq:
            continue
        s = seq[(kind, no)]
        ch = []
        for (tp0, a), (tp1, b) in zip(s, s[1:]):
            for f, _label in HIST_FIELDS:
                if a[f][1] != b[f][1] and a[f][1] and b[f][1]:
                    ch.append([tp1, f, a[f][0], b[f][0]])
        conn.execute("INSERT INTO history VALUES (?,?,?,?,?)", (kind, no, s[0][0], len(s), json.dumps(ch, ensure_ascii=False)))
        n += 1
    return n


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


def mark_rough_geo(conn) -> int:
    """公表データの緯度経度には、区役所などの代表点で入っているものがある（違う住所が何十件も同じ点に重なる）。
    そういう点からの距離は「0.0 km」のように誤って見えるので、画面で距離を出さない印を付ける。"""
    pts: dict[tuple[float, float], set[str]] = {}
    for t in ("offices", "others"):
        for lat, lon, a in conn.execute(f"SELECT lat, lon, coalesce(pref,'')||coalesce(city,'')||coalesce(addr,'') FROM {t} WHERE lat IS NOT NULL"):
            pts.setdefault((round(lat, 6), round(lon, 6)), set()).add(_nk(a))
    rough = [k for k, v in pts.items() if len(v) >= 3]
    n = 0
    for t in ("offices", "others"):
        for lat, lon in rough:
            n += conn.execute(f"UPDATE {t} SET geo_rough=1 WHERE round(lat,6)=? AND round(lon,6)=?", (lat, lon)).rowcount
    return n


def main() -> int:
    tps = timepoints()
    if not tps:
        print(f"生データが無い。先に fetch_sfk.py を実行する（{RAW}）", file=sys.stderr)
        return 2
    latest = tps[-1]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()
    conn = sqlite3.connect(OUT)
    schema(conn)

    n_off = 0
    rows: list[dict] = []
    for code, kind in KINDS.items():
        p = RAW / latest / f"{latest}_{code}.zip"
        if not p.exists():
            print(f"  ! {kind}: {p} が無い", file=sys.stderr)
            continue
        for r in read_csv(p):
            pref, city = split_pref(r["事業所住所（市区町村）"])
            rows.append({"kind": kind, "office_no": r["事業所番号"].strip(), "name": r["事業所の名称"].strip(), "vals": (
                kind, r["事業所番号"].strip(), r["事業所の名称"].strip(), r["事業所の名称_かな"].strip(),
                name_core(r["事業所の名称"]), r["法人の名称"].strip(), r["法人番号"].strip(), r["法人URL"].strip(),
                pref, city, city_key(city), r["事業所住所（番地以降）"].strip(),
                r["事業所電話番号"].strip(), r["事業所FAX番号"].strip(), r["事業所URL"].strip(),
                float(r["事業所緯度"]) if r["事業所緯度"].strip() else None,
                float(r["事業所経度"]) if r["事業所経度"].strip() else None,
                to_int(r["定員"]),
                r["利用可能な時間帯（平日）"].strip(), r["利用可能な時間帯（土曜）"].strip(),
                r["利用可能な時間帯（日曜）"].strip(), r["利用可能な時間帯（祝日）"].strip(),
                r["定休日"].strip(), r["利用可能曜日特記事項（留意事項）"].strip(),
                r["指定機関名"].strip(), r["都道府県コード又は市区町村コード"].strip(),
                end_minutes(r["利用可能な時間帯（平日）"]),
                1 if r["利用可能な時間帯（土曜）"].strip() else 0,
                1 if r["利用可能な時間帯（祝日）"].strip() else 0)})
    save_idmap(assign_ids(rows, load_idmap()))
    for r in rows:
        conn.execute("""INSERT INTO offices
            (id,kind,office_no,name,name_kana,name_core,corp,corp_no,corp_url,
             pref,city,city_key,addr,tel,fax,url,lat,lon,capacity,
             hours_weekday,hours_sat,hours_sun,hours_holiday,closed,note,designator,area_code,wd_end,sat_open,hol_open)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (r["id"], *r["vals"]))
        n_off += 1

    # 時点ごとに、(1) 市区町村別の件数を数え、(2) 事業所番号がいつ最後に載ったかを覚える。
    # 生データを丸ごと持つと 60MB を超える。画面が要るのはこの2つだけ。
    n_counts = 0
    last_seen: dict[tuple[str, str], tuple[str, str, str, str, str, object]] = {}
    for tp in tps:
        for code, kind in KINDS.items():
            p = RAW / tp / f"{tp}_{code}.zip"
            if not p.exists():
                continue
            tally: dict[tuple[str, str], int] = {}
            for r in read_csv(p):
                pref, city = split_pref(r["事業所住所（市区町村）"])
                ck = city_key(city)
                tally[(pref, ck)] = tally.get((pref, ck), 0) + 1
                no = r["事業所番号"].strip()
                if no:
                    last_seen[(kind, no)] = (tp, r["事業所の名称"].strip(), pref, city, ck, to_int(r["定員"]))
            for (pref, ck), n in tally.items():
                conn.execute("INSERT INTO counts (tp,kind,pref,city_key,n) VALUES (?,?,?,?,?)", (tp, kind, pref, ck, n))
                n_counts += 1

    latest_nos = {(k, no) for k, no in conn.execute("SELECT kind, office_no FROM offices WHERE office_no <> ''")}
    n_gone = 0
    for (kind, no), (tp, name, pref, city, ck, cap) in last_seen.items():
        if (kind, no) in latest_nos:
            continue
        conn.execute("INSERT INTO gone (kind,office_no,name,pref,city,city_key,capacity,last_tp) VALUES (?,?,?,?,?,?,?,?)",
                     (kind, no, name, pref, city, ck, cap, tp))
        n_gone += 1

    print(f"公表データでの履歴 {build_history(conn, tps):,}件")
    print(f"同じ法人・近くの就労支援とグループホーム {build_others(conn):,}件")
    print(f"位置が大まかな（代表点の）事業所 {mark_rough_geo(conn):,}件")
    n_closed = apply_closed(conn); n_off -= n_closed
    n_gone = conn.execute("SELECT count(*) FROM gone").fetchone()[0]
    print(f"廃止を確かめて外した事業所 {n_closed}")
    meta = {
        "latest_tp": latest,
        "latest_label": f"{latest[:4]}年{int(latest[4:]):d}月末時点",
        "timepoints": json.dumps(tps),
        "kinds": json.dumps(list(KINDS.values()), ensure_ascii=False),
        "offices": str(n_off),
        "counts_rows": str(n_counts),
        "gone_rows": str(n_gone),
        "source_url": SRC_URL,
        "attribution": ATTRIBUTION,
        "built_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    conn.executemany("INSERT INTO meta (k,v) VALUES (?,?)", list(meta.items()))
    print(f"携帯番号を消した行 {scrub_mobile(conn)}")
    conn.commit()

    # 検算: 種別ごとの件数が CSV の行数と一致するか
    print(f"最新時点 {latest} / 事業所 {n_off:,}件 / 件数表 {n_counts:,}行 / 消えた番号 {n_gone:,}件")
    for kind, n, ncity, cap in conn.execute(
            "SELECT kind, count(*), count(DISTINCT pref||city_key), sum(capacity IS NOT NULL) FROM offices GROUP BY kind"):
        print(f"  {kind}: {n:,}件 / {ncity:,}市区町村 / 定員あり {cap:,}")
    miss = conn.execute("SELECT count(*) FROM offices WHERE lat IS NULL OR lon IS NULL").fetchone()[0]
    print(f"  緯度経度が無い: {miss}件")
    conn.execute("VACUUM")
    conn.close()
    print(f"→ {OUT} ({OUT.stat().st_size/1048576:.1f}MB)")
    return 0


if __name__ == "__main__":
    if "--scrub-only" in sys.argv:  # 作り直さず、いまの SQLite から携帯番号だけ消す
        import sqlite3 as _s
        _c = _s.connect(str(OUT))
        print(f"携帯番号を消した行 {scrub_mobile(_c)}"); _c.commit(); _c.execute("VACUUM"); _c.close(); sys.exit(0)
    raise SystemExit(main())
