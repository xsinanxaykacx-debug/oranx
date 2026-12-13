import json
import os
import re
import sqlite3
from datetime import datetime

DB_PATH = "canli_iddaa.db"
ORANLAR_JSON = "futbol_oranlari.json"
LOG_PATH = "canli_ws_log.jsonl"
WINDOW_SEC = 60.0


def _num(v):
    if v is None or v == "" or str(v).strip() == "-":
        return None
    try:
        return round(float(v), 4)
    except Exception:
        return None


def _str_clean(v):
    if v is None:
        return None
    s = str(v).strip()
    if not s or s == "-":
        return None
    return s


def _parse_dk(val):
    if val is None or val == "" or str(val).strip() == "-":
        return None
    m = re.search(r"\d+", str(val))
    return int(m.group(0)) if m else None


def _parse_ts(ts_val, fallback_dt):
    if not ts_val:
        return fallback_dt
    if isinstance(ts_val, datetime):
        return ts_val
    s = str(ts_val).strip()
    try:
        return datetime.fromisoformat(s)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            continue
    return fallback_dt


def _table_cols(cur, table_name):
    return {r[1] for r in cur.execute(f"PRAGMA table_info({table_name})").fetchall()}


def ensure_schema(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS guncel_maclar (
            eid INTEGER PRIMARY KEY,
            ev_sahibi TEXT,
            deplasman TEXT,
            dk INTEGER,
            skor TEXT,
            ms_1 REAL,
            ms_0 REAL,
            ms_2 REAL,
            kg_var REAL,
            kg_yok REAL,
            sinyal TEXT,
            adim INTEGER DEFAULT 0,
            son_guncelleme TEXT
        )
    """)
    cols = _table_cols(cur, "guncel_maclar")
    additions = [
        ("ev_sahibi", "TEXT"),
        ("deplasman", "TEXT"),
        ("dk", "INTEGER"),
        ("skor", "TEXT"),
        ("ms_1", "REAL"),
        ("ms_0", "REAL"),
        ("ms_2", "REAL"),
        ("kg_var", "REAL"),
        ("kg_yok", "REAL"),
        ("sinyal", "TEXT"),
        ("adim", "INTEGER DEFAULT 0"),
        ("son_guncelleme", "TEXT"),
    ]
    for col_name, col_type in additions:
        if col_name not in cols:
            cur.execute(f"ALTER TABLE guncel_maclar ADD COLUMN {col_name} {col_type}")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS oran_gecmisi (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT,
            kaynak TEXT,
            eid INTEGER,
            dk INTEGER,
            skor TEXT,
            ms_1 REAL,
            ms_0 REAL,
            ms_2 REAL,
            kg_var REAL,
            kg_yok REAL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_gecmis_eid_id ON oran_gecmisi(eid, id)")


def init_db(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    ensure_schema(cur)
    conn.commit()
    return conn


def _state_tuple(dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok):
    return (
        dk,
        _str_clean(skor),
        _num(ms_1),
        _num(ms_0),
        _num(ms_2),
        _num(kg_var),
        _num(kg_yok),
    )



import html as _html, re as _re

def _parse_iy_period_text(raw_val):
    if raw_val is None:
        return None
    if isinstance(raw_val, dict):
        for k in ("iy_skor", "iySkor", "htScore", "ht", "periodScore", "text", "value"):
            if k in raw_val:
                res = _parse_iy_period_text(raw_val.get(k))
                if res:
                    return res
        return None
    s = _html.unescape(str(raw_val)).replace("\xa0", " ").strip()
    if not s or s == "-":
        return None
    m_period = _re.search(r"sr-lmt-plus-scb__result-period[^>]*>.*??Y\s*:?\s*(\d+)\s*[:\-]\s*(\d+)", s, flags=_re.I | _re.S)
    if m_period:
        return f"{int(m_period.group(1))}-{int(m_period.group(2))}"
    m_iy = _re.search(r"\b?Y\b\s*:?\s*(\d+)\s*[:\-]\s*(\d+)", s, flags=_re.I)
    if m_iy:
        return f"{int(m_iy.group(1))}-{int(m_iy.group(2))}"
    m_sc = _re.fullmatch(r"(\d+)\s*[:\-]\s*(\d+)", s)
    if m_sc:
        return f"{int(m_sc.group(1))}-{int(m_sc.group(2))}"
    return None

def _extract_iy_skor(rec, data, row=None):
    for obj in (row, rec, data):
        if isinstance(obj, dict):
            for key in (
                "iy_skor", "iySkor", "?ySkor", "IY_SKOR", "iy", "IY",
                "htScore", "ht_score", "result_period", "resultPeriod",
                "period_text", "periodText", "dom_html", "html"
            ):
                if key in obj:
                    parsed = _parse_iy_period_text(obj.get(key))
                    if parsed:
                        return parsed
    return None

def _ensure_iy_skor_column(cur):
    cols = [r[1] for r in cur.execute("PRAGMA table_info(guncel_maclar)").fetchall()]
    if "iy_skor" not in cols:
        cur.execute("ALTER TABLE guncel_maclar ADD COLUMN iy_skor TEXT")

def _fallback_iy_from_hist(cur, eid, dk, cur_iy):
    if cur_iy:
        return cur_iy
    if dk is None:
        return None
    try:
        dk_int = int(str(dk).strip().split("+")[0])
    except Exception:
        return None
    if dk_int <= 45:
        return None
    row = cur.execute(
        """
        SELECT skor FROM oran_gecmisi
        WHERE eid = ? AND skor IS NOT NULL AND TRIM(skor) != '' AND TRIM(skor) != '-'
          AND CAST(dk AS INTEGER) <= 45
        ORDER BY CAST(dk AS INTEGER) DESC, id DESC
        LIMIT 1
        """,
        (eid,),
    ).fetchone()
    if row and row[0]:
        return _parse_iy_period_text(row[0])
    return None

def insert_history_60s(cur, ts_str, kaynak, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok, window_sec=WINDOW_SEC):
    now_dt = datetime.now()
    cur_dt = _parse_ts(ts_str, now_dt)
    norm_ts = cur_dt.isoformat()
    norm_skor = _str_clean(skor)

    dk_clean = "" if dk is None else str(dk).strip()
    has_dk = bool(dk_clean and dk_clean != "-")

    if has_dk:
        existing = cur.execute("""
            SELECT id, ts, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
            FROM oran_gecmisi
            WHERE eid = ? AND TRIM(CAST(dk AS TEXT)) = ?
            ORDER BY id DESC
            LIMIT 1
        """, (eid, dk_clean)).fetchone()

        if existing is not None:
            row_id, e_ts, e_dk, e_skor, e_1, e_0, e_2, e_kv, e_ky = existing
            old_state = _state_tuple(e_dk, e_skor, e_1, e_0, e_2, e_kv, e_ky)
            new_state = _state_tuple(dk, norm_skor, ms_1, ms_0, ms_2, kg_var, kg_yok)
            if old_state == new_state:
                return False

            cur.execute("""
                UPDATE oran_gecmisi
                SET ts = ?,
                    kaynak = ?,
                    skor = COALESCE(NULLIF(?, ''), skor),
                    ms_1 = COALESCE(?, ms_1),
                    ms_0 = COALESCE(?, ms_0),
                    ms_2 = COALESCE(?, ms_2),
                    kg_var = COALESCE(?, kg_var),
                    kg_yok = COALESCE(?, kg_yok)
                WHERE id = ?
            """, (
                norm_ts,
                kaynak,
                norm_skor,
                _num(ms_1),
                _num(ms_0),
                _num(ms_2),
                _num(kg_var),
                _num(kg_yok),
                row_id,
            ))
            return True

        cur.execute("""
            INSERT INTO oran_gecmisi (ts, kaynak, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            norm_ts,
            kaynak,
            eid,
            dk,
            norm_skor,
            _num(ms_1),
            _num(ms_0),
            _num(ms_2),
            _num(kg_var),
            _num(kg_yok),
        ))
        return True

    new_state = _state_tuple(dk, norm_skor, ms_1, ms_0, ms_2, kg_var, kg_yok)
    last_row = cur.execute("""
        SELECT ts, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
        FROM oran_gecmisi
        WHERE eid = ?
        ORDER BY id DESC
        LIMIT 1
    """, (eid,)).fetchone()

    if last_row is not None:
        last_ts_str, l_dk, l_skor, l_1, l_0, l_2, l_kv, l_ky = last_row
        last_state = _state_tuple(l_dk, l_skor, l_1, l_0, l_2, l_kv, l_ky)
        if last_state == new_state:
            return False

        skor_degisti = (_str_clean(l_skor) != norm_skor)
        if not skor_degisti:
            last_dt = _parse_ts(last_ts_str, cur_dt)
            elapsed = (cur_dt - last_dt).total_seconds()
            if 0 <= elapsed < window_sec:
                return False

    cur.execute("""
        INSERT INTO oran_gecmisi (ts, kaynak, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        norm_ts,
        kaynak,
        eid,
        dk,
        norm_skor,
        _num(ms_1),
        _num(ms_0),
        _num(ms_2),
        _num(kg_var),
        _num(kg_yok),
    ))
    return True

def _extract_odds_from_ws_data(data, ms_1, ms_0, ms_2, kg_var, kg_yok):
    """
    currentOdds / currentEvents icindeki m[].o[] yapisi veya duz anahtarlardan oran cikarir.
    """
    if not isinstance(data, dict):
        return ms_1, ms_0, ms_2, kg_var, kg_yok

    for k1, k0, k2 in (("1", "0", "2"), ("ms1", "ms0", "ms2"), ("MS_1", "MS_0", "MS_2")):
        v1 = _num(data.get(k1))
        v0 = _num(data.get(k0))
        v2 = _num(data.get(k2))
        if v1 is not None:
            ms_1 = v1
        if v0 is not None:
            ms_0 = v0
        if v2 is not None:
            ms_2 = v2

    markets = data.get("m")
    if isinstance(markets, list):
        for mkt in markets:
            if not isinstance(mkt, dict):
                continue
            outcomes = mkt.get("o")
            if not isinstance(outcomes, list):
                continue

            # Klasik 3 secenekli (n=1, 2, 3 veya na="1"/"0"/"2") marketleri yakala
            by_n = {}
            by_na = {}
            for opt in outcomes:
                if not isinstance(opt, dict):
                    continue
                val = _num(opt.get("o"))
                if val is None:
                    continue
                n_val = opt.get("n")
                na_val = str(opt.get("na") or "").strip().lower()
                if n_val is not None:
                    by_n[str(n_val)] = val
                if na_val:
                    by_na[na_val] = val

            if {"1", "2", "3"}.issubset(by_n.keys()) and not any(x in by_na for x in ("1 ve 0", "1 ve 2", "0 ve 2", "evet", "hayir")):
                if ms_1 is None and ms_0 is None and ms_2 is None:
                    ms_1 = by_n["1"]
                    ms_0 = by_n["2"]
                    ms_2 = by_n["3"]
            elif {"1", "0", "2"}.issubset(by_n.keys()):
                ms_1 = by_n["1"]
                ms_0 = by_n["0"]
                ms_2 = by_n["2"]

            if "evet" in by_na or "hayir" in by_na or "hayır" in by_na:
                if by_na.get("evet") is not None:
                    kg_var = by_na["evet"]
                kv_no = by_na.get("hayir") if by_na.get("hayir") is not None else by_na.get("hayır")
                if kv_no is not None:
                    kg_yok = kv_no

    return ms_1, ms_0, ms_2, kg_var, kg_yok


def _parse_matched_context(ctx_text):
    """
    Ornek: "79' Kagoshima United Matsumoto Y 0 1 15.30 3.14 1.12 2.60 1.41 ..."
    """
    dk_val = None
    skor_val = None
    odds_list = []
    if not ctx_text or not isinstance(ctx_text, str):
        return dk_val, skor_val, odds_list

    s = ctx_text.strip()
    m_dk = re.search(r"\b(\d{1,3})\s*'", s)
    if m_dk:
        dk_val = int(m_dk.group(1))

    m_sc = re.search(r"\b(\d{1,2})\s+(\d{1,2})\s+\d+\.\d{2}\b", s)
    if m_sc:
        skor_val = f"{int(m_sc.group(1))}-{int(m_sc.group(2))}"

    for tok in re.findall(r"\b\d+\.\d{2}\b", s):
        fv = _num(tok)
        if fv is not None:
            odds_list.append(fv)

    return dk_val, skor_val, odds_list


def sync_from_json_and_log(db_path=DB_PATH, json_path=ORANLAR_JSON, log_path=LOG_PATH, window_sec=WINDOW_SEC):
    conn = init_db(db_path)
    cur = conn.cursor()
    now_iso = datetime.now().isoformat()

    inserted_hist = 0
    skipped_filter = 0
    updated_matches = 0

    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            rows = json.load(f)
        if isinstance(rows, list):
            for r in rows:
                if not isinstance(r, dict) or r.get("eid") is None:
                    continue
                eid = int(r["eid"])
                ev_new = _str_clean(r.get("Ev") or r.get("ev_sahibi"))
                dep_new = _str_clean(r.get("Deplasman") or r.get("deplasman"))
                dk_new = _parse_dk(r.get("Dk") or r.get("dk"))
                skor_new = _str_clean(r.get("Skor") or r.get("skor"))
                ms_1_new = _num(r.get("MS 1") if "MS 1" in r else (r.get("MS_1") if "MS_1" in r else r.get("ms_1")))
                ms_0_new = _num(r.get("MS 0") if "MS 0" in r else (r.get("MS_0") if "MS_0" in r else r.get("ms_0")))
                ms_2_new = _num(r.get("MS 2") if "MS 2" in r else (r.get("MS_2") if "MS_2" in r else r.get("ms_2")))
                kg_var_new = _num(r.get("KG Var") if "KG Var" in r else (r.get("KG_Var") if "KG_Var" in r else r.get("kg_var")))
                kg_yok_new = _num(r.get("KG Yok") if "KG Yok" in r else (r.get("KG_Yok") if "KG_Yok" in r else r.get("kg_yok")))

                existing = cur.execute("""
                    SELECT ev_sahibi, deplasman, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
                    FROM guncel_maclar
                    WHERE eid = ?
                """, (eid,)).fetchone()

                if existing:
                    ev = ev_new if ev_new is not None else _str_clean(existing[0])
                    dep = dep_new if dep_new is not None else _str_clean(existing[1])
                    dk = dk_new if dk_new is not None else existing[2]
                    skor = skor_new if skor_new is not None else _str_clean(existing[3])
                    ms_1 = ms_1_new if ms_1_new is not None else existing[4]
                    ms_0 = ms_0_new if ms_0_new is not None else existing[5]
                    ms_2 = ms_2_new if ms_2_new is not None else existing[6]
                    kg_var = kg_var_new if kg_var_new is not None else existing[7]
                    kg_yok = kg_yok_new if kg_yok_new is not None else existing[8]
                else:
                    ev, dep, dk, skor = ev_new, dep_new, dk_new, skor_new
                    ms_1, ms_0, ms_2 = ms_1_new, ms_0_new, ms_2_new
                    kg_var, kg_yok = kg_var_new, kg_yok_new

                if insert_history_60s(cur, now_iso, "json", eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok, window_sec):
                    inserted_hist += 1
                else:
                    skipped_filter += 1

                adim_cnt = cur.execute("SELECT COUNT(*) FROM oran_gecmisi WHERE eid = ?", (eid,)).fetchone()[0]
                _ensure_iy_skor_column(cur)
                iy_new = _extract_iy_skor(None, None, r)
                cur_iy_db = cur.execute("SELECT iy_skor FROM guncel_maclar WHERE eid = ?", (eid,)).fetchone()
                iy_val = iy_new or (cur_iy_db[0] if cur_iy_db and cur_iy_db[0] else None)
                iy_val = _fallback_iy_from_hist(cur, eid, dk, iy_val)
                cur.execute("""
                    INSERT INTO guncel_maclar (
                        eid, ev_sahibi, deplasman, dk, skor, iy_skor, ms_1, ms_0, ms_2, kg_var, kg_yok, adim, son_guncelleme
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(eid) DO UPDATE SET
                        ev_sahibi = COALESCE(NULLIF(TRIM(excluded.ev_sahibi), ''), guncel_maclar.ev_sahibi),
                        deplasman = COALESCE(NULLIF(TRIM(excluded.deplasman), ''), guncel_maclar.deplasman),
                        dk = COALESCE(excluded.dk, guncel_maclar.dk),
                        skor = COALESCE(NULLIF(TRIM(excluded.skor), ''), guncel_maclar.skor),
                        iy_skor = COALESCE(NULLIF(TRIM(excluded.iy_skor), ''), guncel_maclar.iy_skor),
                        ms_1 = COALESCE(excluded.ms_1, guncel_maclar.ms_1),
                        ms_0 = COALESCE(excluded.ms_0, guncel_maclar.ms_0),
                        ms_2 = COALESCE(excluded.ms_2, guncel_maclar.ms_2),
                        kg_var = COALESCE(excluded.kg_var, guncel_maclar.kg_var),
                        kg_yok = COALESCE(excluded.kg_yok, guncel_maclar.kg_yok),
                        adim = excluded.adim,
                        son_guncelleme = COALESCE(NULLIF(TRIM(excluded.son_guncelleme), ''), guncel_maclar.son_guncelleme)
                """, (eid, ev, dep, dk, skor, iy_val, ms_1, ms_0, ms_2, kg_var, kg_yok, adim_cnt, now_iso))
                updated_matches += 1

    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                eid_raw = rec.get("eid")
                if eid_raw is None and isinstance(rec.get("data"), dict):
                    eid_raw = rec["data"].get("id") or rec["data"].get("eid")
                if eid_raw is None:
                    continue
                eid = int(eid_raw)
                ts = _str_clean(rec.get("ts")) or now_iso
                target = str(rec.get("target") or "ws")
                data = rec.get("data") if isinstance(rec.get("data"), dict) else {}

                cur_row = cur.execute(
                    "SELECT dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok FROM guncel_maclar WHERE eid = ?",
                    (eid,)
                ).fetchone()
                if not cur_row:
                    continue

                dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok = cur_row

                if target == "currentScore":
                    m_dk = _parse_dk(data.get("min") or data.get("dk"))
                    if m_dk is not None:
                        dk = m_dk
                elif target == "domScore":
                    ht_r = data.get("ht", {}).get("r") if isinstance(data.get("ht"), dict) else None
                    at_r = data.get("at", {}).get("r") if isinstance(data.get("at"), dict) else None
                    if ht_r is not None and at_r is not None:
                        new_skor = _str_clean(f"{ht_r}-{at_r}")
                        if new_skor is not None:
                            skor = new_skor
                    ctx_dk, ctx_skor, ctx_odds = _parse_matched_context(data.get("matched_context"))
                    if ctx_dk is not None:
                        dk = ctx_dk
                    if ctx_skor is not None:
                        skor = ctx_skor
                    if len(ctx_odds) >= 5:
                        if ms_1 is None and ms_0 is None and ms_2 is None:
                            ms_1, ms_0, ms_2 = ctx_odds[0], ctx_odds[1], ctx_odds[2]
                        if kg_var is None and kg_yok is None:
                            kg_var, kg_yok = ctx_odds[3], ctx_odds[4]
                else:
                    ms_1, ms_0, ms_2, kg_var, kg_yok = _extract_odds_from_ws_data(
                        data, ms_1, ms_0, ms_2, kg_var, kg_yok
                    )

                if insert_history_60s(cur, ts, target, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok, window_sec):
                    inserted_hist += 1
                else:
                    skipped_filter += 1

                adim_cnt = cur.execute("SELECT COUNT(*) FROM oran_gecmisi WHERE eid = ?", (eid,)).fetchone()[0]
                _ensure_iy_skor_column(cur)
                iy_log = _extract_iy_skor(rec, data, None)
                cur_iy_row = cur.execute("SELECT iy_skor FROM guncel_maclar WHERE eid = ?", (eid,)).fetchone()
                iy_log_val = iy_log or (cur_iy_row[0] if cur_iy_row and cur_iy_row[0] else None)
                iy_log_val = _fallback_iy_from_hist(cur, eid, dk, iy_log_val)
                cur.execute("""
                    UPDATE guncel_maclar
                    SET dk = COALESCE(?, dk),
                        skor = COALESCE(NULLIF(TRIM(?), ''), skor),
                        iy_skor = COALESCE(NULLIF(TRIM(?), ''), iy_skor),
                        ms_1 = COALESCE(?, ms_1),
                        ms_0 = COALESCE(?, ms_0),
                        ms_2 = COALESCE(?, ms_2),
                        kg_var = COALESCE(?, kg_var),
                        kg_yok = COALESCE(?, kg_yok),
                        adim = ?,
                        son_guncelleme = COALESCE(NULLIF(TRIM(?), ''), son_guncelleme)
                    WHERE eid = ?
                """, (dk, skor, iy_log_val, ms_1, ms_0, ms_2, kg_var, kg_yok, adim_cnt, ts, eid))

    conn.commit()
    conn.close()
    print(
        f"[ARSIV] Mac: {updated_matches} | Yeni gecmis (60sn): {inserted_hist} "
        f"| Atlanan (ayni/60sn ici): {skipped_filter}"
    )


if __name__ == "__main__":
    sync_from_json_and_log()
