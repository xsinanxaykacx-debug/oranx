def _exor_load_c3():
    c3_map = globals().get("_EXOR_C3_MAP")
    if c3_map is not None:
        return c3_map
    c3_map = {}
    try:
        import json as _json
        if os.path.exists("cap_3.json"):
            with open("cap_3.json", "r", encoding="utf-8-sig", errors="replace") as fp:
                raw = _json.load(fp)
            data = raw.get("data") if isinstance(raw, dict) else raw
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("i") is not None:
                        c3_map[str(item["i"])] = (
                            str(item.get("cid") or "").strip(),
                            str(item.get("n") or item.get("sn") or "").strip(),
                        )
            elif isinstance(data, dict):
                for k, item in data.items():
                    if isinstance(item, dict):
                        cid_k = str(item.get("i") or item.get("id") or k)
                        c3_map[cid_k] = (
                            str(item.get("cid") or "").strip(),
                            str(item.get("n") or item.get("sn") or "").strip(),
                        )
    except Exception:
        pass
    globals()["_EXOR_C3_MAP"] = c3_map
    return c3_map


def _exor_fmt_tarih(d_val):
    if d_val is None or str(d_val).strip() == "":
        return "-"
    try:
        from datetime import datetime as _dt
        ts = float(d_val)
        if ts > 1e12:
            ts /= 1000.0
        return _dt.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        s = str(d_val).strip()
        return s if s else "-"


def _exor_get_fo_tarih():
    fp_path = "futbol_oranlari.json"
    cache = globals().get("_EXOR_FO_TARIH_CACHE")
    try:
        mtime = os.path.getmtime(fp_path) if os.path.exists(fp_path) else None
    except Exception:
        mtime = None
    if isinstance(cache, tuple) and cache[0] == mtime:
        return cache[1]
    out = {}
    if mtime is not None:
        try:
            import json as _json
            with open(fp_path, "r", encoding="utf-8-sig", errors="replace") as fp:
                rows = _json.load(fp)
            if isinstance(rows, list):
                for item in rows:
                    if isinstance(item, dict) and item.get("eid") is not None:
                        eid_s = str(item["eid"]).strip()
                        dt_s = str(item.get("Mac_Tarihi") or item.get("mac_tarihi") or item.get("Zaman") or "").strip()
                        if eid_s and dt_s:
                            out[eid_s] = dt_s
        except Exception:
            pass
    globals()["_EXOR_FO_TARIH_CACHE"] = (mtime, out)
    return out


def _exor_ev_meta(ev, fallback_rec=None):
    ev = ev or {}
    fb = fallback_rec or {}
    c3 = _exor_load_c3()
    ci = ev.get("ci") if ev.get("ci") is not None else fb.get("ci")
    ulke, lig = c3.get(str(ci), ("", "")) if ci is not None else ("", "")
    ulke = ulke or str(ev.get("Ulke") or ev.get("ulke") or fb.get("Ulke") or fb.get("ulke") or "").strip() or "-"
    lig = lig or str(ev.get("Lig") or ev.get("lig") or fb.get("Lig") or fb.get("lig") or "").strip() or "-"
    d_raw = ev.get("d")
    if d_raw in (None, ""):
        d_raw = ev.get("Mac_Tarihi") or ev.get("mac_tarihi") or fb.get("Mac_Tarihi") or fb.get("mac_tarihi")
    tarih = _exor_fmt_tarih(d_raw)
    return tarih, ulke, lig


def _bulten_meta_lookup(json_path="futbol_oranlari.json"):
    import json
    out = {}
    try:
        with open(json_path, "r", encoding="utf-8", errors="replace") as fp:
            rows = json.load(fp)
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict) and r.get("eid") is not None:
                    out[str(r.get("eid")).strip()] = {
                        "tarih": str(r.get("Mac_Tarihi") or r.get("mac_tarihi") or r.get("Zaman") or "-").strip() or "-",
                        "ulke": str(r.get("Ulke") or r.get("ulke") or "-").strip() or "-",
                        "lig": str(r.get("Lig") or r.get("lig") or "-").strip() or "-",
                    }
    except Exception:
        pass
    return out

import csv
import io
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "canli_iddaa.db")
EVENTS_PATH = os.path.join(BASE_DIR, "fresh_events.json")
FALLBACK_EVENTS = os.path.join(BASE_DIR, "cap_14.json")

auto_state = {
    "enabled": False,
    "dom_score_enabled": True,
    "interval_sec": 30,
    "last_run": "",
    "last_status": "Beklemede",
    "run_count": 0,
}
auto_lock = threading.Lock()
sync_lock = threading.Lock()


def _to_float_or_none(v):
    if v is None or v == "":
        return None
    try:
        num = float(v)
        return None if math.isnan(num) or math.isinf(num) else num
    except Exception:
        return None



def _parse_goal_total(skor_val):
    s = str(skor_val or "").strip()
    if "-" not in s:
        return None
    parts = s.split("-", 1)
    a, b = parts[0].strip(), parts[1].strip()
    if a.isdigit() and b.isdigit():
        return int(a) + int(b)
    return None


def _clean_timeline_rows(rows):
    def _sort_key(item):
        ts_val = str(item.get("ts") or "").strip()
        rid = int(item.get("id") or item.get("rowid") or 0)
        return (0 if ts_val else 1, ts_val, rid)

    ordered = sorted(rows, key=_sort_key)
    cleaned = []
    prev_state = None
    max_dk = None
    max_goals = None

    for r in ordered:
        dk_raw = r.get("dk")
        try:
            dk_val = int(dk_raw) if dk_raw is not None and str(dk_raw).strip() != "" else None
        except (ValueError, TypeError):
            dk_val = None

        skor_str = (r.get("skor") or "").strip()
        goals_val = _parse_goal_total(skor_str)

        if dk_val is not None and max_dk is not None and (max_dk - dk_val) > 3:
            continue

        if goals_val is not None and max_goals is not None and goals_val < max_goals:
            continue

        state = (
            dk_val,
            skor_str,
            _to_float_or_none(r.get("ms_1")),
            _to_float_or_none(r.get("ms_0")),
            _to_float_or_none(r.get("ms_2")),
            _to_float_or_none(r.get("kg_var")),
            _to_float_or_none(r.get("kg_yok")),
        )
        if prev_state is not None and state == prev_state:
            continue

        cleaned.append(r)
        prev_state = state
        if dk_val is not None:
            max_dk = dk_val if max_dk is None else max(max_dk, dk_val)
        if goals_val is not None:
            max_goals = goals_val if max_goals is None else max(max_goals, goals_val)

    return cleaned

def _has_valid_skor(skor_val):
    s = str(skor_val or "").strip()
    if not s or s == "-" or "-" not in s:
        return False
    a, b = [p.strip() for p in s.split("-", 1)]
    return a.isdigit() and b.isdigit()


def compute_signal(row, prev_hist=None):
    m1 = _to_float_or_none(row.get("ms_1"))
    m0 = _to_float_or_none(row.get("ms_0"))
    m2 = _to_float_or_none(row.get("ms_2"))
    kgv = _to_float_or_none(row.get("kg_var"))
    kgy = _to_float_or_none(row.get("kg_yok"))
    skor = (row.get("skor") or "").strip()
    valid_skor = _has_valid_skor(skor)

    if m1 is None and m0 is None and m2 is None and kgv is None and kgy is None:
        return "ASKI"

    tags = []
    for label, val, prev_k in (("MS1", m1, "ms_1"), ("MS0", m0, "ms_0"), ("MS2", m2, "ms_2")):
        prev_v = _to_float_or_none(prev_hist.get(prev_k)) if prev_hist else None
        if val is not None and val <= 1.15 and (prev_v is None or prev_v > 1.15):
            tags.append(f"DUSUK {val:.2f} ({label})")

    if prev_hist:
        prev_skor = (prev_hist.get("skor") or "").strip()
        prev_valid = _has_valid_skor(prev_skor)
        score_changed = False
        if valid_skor and skor != prev_skor and (prev_valid or prev_skor in ("", "-")):
            if not prev_valid:
                score_changed = True
            else:
                try:
                    ph, pa = [int(x.strip()) for x in prev_skor.split("-", 1)]
                    ch, ca = [int(x.strip()) for x in skor.split("-", 1)]
                    diff_tot = (ch + ca) - (ph + pa)
                    if ch >= ph and ca >= pa and 1 <= diff_tot <= 1:
                        score_changed = True
                except ValueError:
                    score_changed = False
        if score_changed:
            from_lbl = prev_skor if prev_valid else "0-0?"
            tags.append(f"SKOR {from_lbl}->{skor}")

        if not score_changed:
            for label, cur_v, prev_k in (
                ("MS1", m1, "ms_1"),
                ("MS0", m0, "ms_0"),
                ("MS2", m2, "ms_2"),
                ("KGV", kgv, "kg_var"),
                ("KGY", kgy, "kg_yok"),
            ):
                prev_v = _to_float_or_none(prev_hist.get(prev_k))
                if cur_v is not None and prev_v is not None and prev_v > 0:
                    diff_abs = abs(cur_v - prev_v)
                    diff_pct = diff_abs / prev_v
                    if diff_abs >= 0.12 or diff_pct >= 0.07:
                        yon = "UP" if cur_v > prev_v else "DN"
                        tags.append(f"KIRILMA {label} {yon}")

    return " | ".join(tags) if tags else "-"


def _auto_sync_loop():
    while True:
        with auto_lock:
            enabled = bool(auto_state.get("enabled"))
            interval = max(5, int(auto_state.get("interval_sec") or 30))
            use_dom = bool(auto_state.get("dom_score_enabled"))
        if enabled:
            ok, msg = run_sync_once(include_dom=use_dom)
            with auto_lock:
                auto_state["last_message"] = msg
        time.sleep(interval)


def run_sync_once(include_dom=None):
    # Manual and scheduled runs share one non-blocking lock; subprocesses never overlap.
    if not sync_lock.acquire(blocking=False):
        return False, "İşlem zaten sürüyor; ikinci istek atlandı."

    with auto_lock:
        use_dom = auto_state["dom_score_enabled"] if include_dom is None else bool(include_dom)
        auto_state["running"] = True

    try:
        r1 = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "futbol_oran_cek.py")],
            cwd=BASE_DIR, capture_output=True, text=True, timeout=60,
        )

        r_dom = None
        if use_dom and os.path.exists(os.path.join(BASE_DIR, "ws_canli_kaydet.py")):
            r_dom = subprocess.run(
                [sys.executable, os.path.join(BASE_DIR, "ws_canli_kaydet.py")],
                cwd=BASE_DIR, capture_output=True, text=True, timeout=120,
            )

        r2 = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "sqlite_arsivle.py")],
            cwd=BASE_DIR, capture_output=True, text=True, timeout=60,
        )

        def _tail(result):
            if result is None:
                return ""
            lines = (result.stdout or "").strip().splitlines()
            err_lines = (result.stderr or "").strip().splitlines()
            detail = lines[-1] if lines else ""
            if result.returncode != 0:
                err = err_lines[-1] if err_lines else (detail or "ayrıntı yok")
                return f"rc={result.returncode}: {err}"
            return detail or f"rc={result.returncode}"

        parts = [f"Oran: {_tail(r1)}"]
        if r_dom is not None:
            parts.append(f"DOM/WS: {_tail(r_dom)}")
        parts.append(f"SQLite: {_tail(r2)}")
        ok = r1.returncode == 0 and r2.returncode == 0 and (r_dom is None or r_dom.returncode == 0)
        msg = f"{'OK' if ok else 'UYARI'} | " + " | ".join(parts)

        with auto_lock:
            auto_state["last_run"] = time.strftime("%H:%M:%S")
            auto_state["last_status"] = msg
            auto_state["last_message"] = msg
            auto_state["run_count"] = int(auto_state.get("run_count") or 0) + 1
        return ok, msg
    except Exception as exc:
        msg = f"HATA | {type(exc).__name__}: {exc}"
        with auto_lock:
            auto_state["last_run"] = time.strftime("%H:%M:%S")
            auto_state["last_status"] = msg
            auto_state["last_message"] = msg
        return False, msg
    finally:
        with auto_lock:
            auto_state["running"] = False
        sync_lock.release()


def load_bulletin_matches():
    try:
        from bulten_okuyucu import load_bulletin_matches as external_loader
        data = external_loader()
        if data:
            return data
    except Exception:
        pass

    path = EVENTS_PATH if os.path.exists(EVENTS_PATH) else FALLBACK_EVENTS
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    events = []
    if isinstance(payload, dict):
        if isinstance(payload.get("events"), list):
            events = payload["events"]
        elif isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("events"), list):
            events = payload["data"]["events"]
        elif isinstance(payload.get("data"), list):
            events = payload["data"]
    elif isinstance(payload, list):
        events = payload

    out = []
    for ev in events:
        if not isinstance(ev, dict) or ev.get("sid") != 1:
            continue
        ms_1 = ms_0 = ms_2 = None
        kg_var = kg_yok = None
        for m in (ev.get("m") or []):
            if not isinstance(m, dict):
                continue
            odd_by_no = {
                o.get("no"): o.get("odd")
                for o in (m.get("o") or [])
                if isinstance(o, dict) and "no" in o
            }
            if m.get("t") == 4 and m.get("st") == 4 and m.get("sov") is None:
                ms_1, ms_0, ms_2 = odd_by_no.get(1), odd_by_no.get(2), odd_by_no.get(3)
            elif m.get("t") == 4 and m.get("st") == 131:
                kg_var, kg_yok = odd_by_no.get(1), odd_by_no.get(2)

        out.append({
            "eid": ev.get("i"),
            "s": ev.get("s"),
            "ev": ev.get("hn", ""),
            "deplasman": ev.get("an", ""),
            "tarih": _exor_ev_meta(ev)[0],
            "ulke": _exor_ev_meta(ev)[1],
            "lig": _exor_ev_meta(ev)[2],
            "ms_1": ms_1,
            "ms_0": ms_0,
            "ms_2": ms_2,
            "kg_var": kg_var,
            "kg_yok": kg_yok,
            "market_sayisi": len(ev.get("m") or []),
        })
    return out



def _resolve_iy_skor_from_history(cur, eid_val, cur_dk=None, cur_iy=None):
    import re as _re
    if cur_iy and str(cur_iy).strip() not in ("", "-", "None", "null"):
        return str(cur_iy).strip().replace(" ", "")
    eid_s = str(eid_val or "").strip()
    if not eid_s:
        return "-"
    try:
        rows = cur.execute(
            "SELECT dk, skor FROM oran_gecmisi WHERE CAST(eid AS TEXT) = ? ORDER BY rowid ASC",
            (eid_s,),
        ).fetchall()
    except Exception:
        return "-"
    best_dk = -1
    best_skor = None
    dk45_skor = None
    for r in rows or []:
        if isinstance(r, dict):
            dk_v, sk_v = r.get("dk"), r.get("skor")
        elif hasattr(r, "keys"):
            keys = r.keys()
            dk_v = r["dk"] if "dk" in keys else None
            sk_v = r["skor"] if "skor" in keys else None
        else:
            dk_v = r[0] if len(r) > 0 else None
            sk_v = r[1] if len(r) > 1 else None
        sk_str = "" if sk_v is None else str(sk_v).strip()
        if not _re.match(r"^\d+\s*-\s*\d+$", sk_str):
            continue
        sk_clean = sk_str.replace(" ", "")
        m = _re.match(r"^(\d{1,3})", "" if dk_v is None else str(dk_v).strip())
        if not m:
            continue
        d_num = int(m.group(1))
        if d_num == 45:
            dk45_skor = sk_clean
        if d_num <= 45 and d_num >= best_dk:
            best_dk = d_num
            best_skor = sk_clean
    return dk45_skor or best_skor or "-"
def load_live_and_timeline(eid=None, max_age_minutes=5):
    if not os.path.exists(DB_PATH):
        return [], []
    from datetime import datetime

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    raw_rows = [
        dict(r) for r in cur.execute("""
            SELECT g.*, COUNT(h.id) AS adim_sayisi
            FROM guncel_maclar g
            LEFT JOIN oran_gecmisi h ON g.eid = h.eid
            WHERE (g.dk IS NOT NULL AND TRIM(CAST(g.dk AS TEXT)) != '' AND TRIM(CAST(g.dk AS TEXT)) != '-')
               OR (g.skor IS NOT NULL AND TRIM(CAST(g.skor AS TEXT)) != '' AND TRIM(CAST(g.skor AS TEXT)) != '-')
            GROUP BY g.eid
            ORDER BY adim_sayisi DESC, g.eid
        """).fetchall()
    ]

    def _parse_ts(val):
        if not val:
            return None
        s = str(val).strip()
        try:
            parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone().replace(tzinfo=None)
            return parsed
        except ValueError:
            pass
        for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(s[:26], fmt)
            except ValueError:
                continue
        return None

    # Güncellik her zaman gerçek yerel sistem saatine göre hesaplanır.
    ref_time = datetime.now()

    inactive_tokens = {"ms", "ft", "bitti", "pasif", "iptal", "ertelendi", "ert", "post", "canc", "abandoned", "-"}

    def _is_active_live(row):
        import re as _re

        if ref_time is not None and max_age_minutes is not None:
            rt = _parse_ts(row.get("son_guncelleme"))
            if rt is None:
                return False
            age_min = (ref_time - rt).total_seconds() / 60.0
            if age_min > max_age_minutes:
                return False

        dk_raw = "" if row.get("dk") is None else str(row.get("dk")).strip()
        dk_low = dk_raw.lower()
        skor_raw = "" if row.get("skor") is None else str(row.get("skor")).strip()
        skor_low = skor_raw.lower()

        if dk_low in inactive_tokens or skor_low in inactive_tokens:
            return False

        dk_norm = dk_low.replace("'", "").strip()
        m_dk = _re.match(r"^(\d{1,3})(?:\+(\d{1,2}))?$", dk_norm)
        dk_num = int(m_dk.group(1)) if m_dk else (int(dk_norm) if dk_norm.isdigit() else None)
        # 90. dakika ve 90+N uzatmalar da canlı maçtır.
        has_live_dk = dk_num is not None
        has_valid_skor = bool(_re.match(r"^\d+\s*-\s*\d+$", skor_raw))
        return has_live_dk or has_valid_skor

    live_rows = [r for r in raw_rows if _is_active_live(r)]

    h_cols = {c[1] for c in cur.execute("PRAGMA table_info(oran_gecmisi)").fetchall()}
    has_kg = ("kg_var" in h_cols) and ("kg_yok" in h_cols)
    order_col = "id DESC, rowid DESC" if "id" in h_cols else "rowid DESC"

    def _prev_diff(eid_val, col_name, cur_val):
        if cur_val is None:
            row = cur.execute(f"""
                SELECT {col_name} AS v
                FROM oran_gecmisi
                WHERE eid = ? AND {col_name} IS NOT NULL
                ORDER BY {order_col}
                LIMIT 1 OFFSET 1
            """, (eid_val,)).fetchone()
            return row["v"] if row else None
        row = cur.execute(f"""
            SELECT {col_name} AS v
            FROM oran_gecmisi
            WHERE eid = ? AND {col_name} IS NOT NULL AND ABS({col_name} - ?) > 1e-9
            ORDER BY {order_col}
            LIMIT 1
        """, (eid_val, cur_val)).fetchone()
        return row["v"] if row else None

    for r in live_rows:
        e_id = r["eid"]
        r["prev_ms_1"] = _prev_diff(e_id, "ms_1", r.get("ms_1"))
        r["prev_ms_0"] = _prev_diff(e_id, "ms_0", r.get("ms_0"))
        r["prev_ms_2"] = _prev_diff(e_id, "ms_2", r.get("ms_2"))
        if has_kg:
            r["prev_kg_var"] = _prev_diff(e_id, "kg_var", r.get("kg_var"))
            r["prev_kg_yok"] = _prev_diff(e_id, "kg_yok", r.get("kg_yok"))
        else:
            r["prev_kg_var"] = None
            r["prev_kg_yok"] = None

    timeline = []
    if eid is not None and str(eid).strip() != "":
        timeline = _clean_timeline_rows([
            dict(x) for x in cur.execute("""
                SELECT *
                FROM oran_gecmisi
                WHERE eid = ?
                ORDER BY id ASC, rowid ASC
            """, (eid,)).fetchall()
        ])

    conn.close()
    
    _ev_by_eid = {}
    try:
        import json as _json
        _cand_files = ["cap_14.json", "fresh_events.json", "futbol_oranlari.json"]
        for _p in (globals().get("EVENTS_PATH"), globals().get("FALLBACK_EVENTS")):
            if _p and _p not in _cand_files:
                _cand_files.append(_p)
        for _p in _cand_files:
            if not _p or not os.path.exists(_p):
                continue
            with open(_p, "r", encoding="utf-8-sig", errors="replace") as _fp:
                _raw = _json.load(_fp)
            _evs = []
            if isinstance(_raw, dict):
                for _k in ("events", "data", "matches", "items"):
                    _v = _raw.get(_k)
                    if isinstance(_v, list):
                        _evs = _v
                        break
                    if isinstance(_v, dict) and isinstance(_v.get("events"), list):
                        _evs = _v["events"]
                        break
                if not _evs:
                    for _k, _v in _raw.items():
                        if isinstance(_v, dict) and (_v.get("i") is not None or _v.get("eid") is not None):
                            _evs.append(_v)
            elif isinstance(_raw, list):
                _evs = _raw
            for _e in _evs:
                if not isinstance(_e, dict):
                    continue
                _eid_raw = _e.get("i") if _e.get("i") is not None else (_e.get("eid") if _e.get("eid") is not None else _e.get("id"))
                if _eid_raw is not None:
                    _ek = str(_eid_raw)
                    if _ek not in _ev_by_eid:
                        _ev_by_eid[_ek] = _e
                    else:
                        _merged = dict(_ev_by_eid[_ek])
                        for _mk, _mv in _e.items():
                            if _mv not in (None, ""):
                                _merged[_mk] = _mv
                        _ev_by_eid[_ek] = _merged
    except Exception:
        pass

    # API s=1 durumunu dakika/skor alanlarindan bagimsiz esas al.
    # Yalnizca yakin zamanda guncellenmis kaynak dosyalari kullan.
    _live_event_by_eid = {}
    _live_source_mtime = 0
    _live_now_ts = time.time()
    _live_max_age_sec = max(60, int(max_age_minutes * 60)) if max_age_minutes is not None else 300
    # Tek kaynak sec: eski yedek dosyalar guncel API sonucunu ezmesin.
    _live_source_candidates = (
        (os.path.join(BASE_DIR, "fresh_events.json"), False),
        (os.path.join(BASE_DIR, "futbol_oranlari.json"), True),
        (os.path.join(BASE_DIR, "cap_14.json"), False),
    )
    for _source_path, _is_futbol_rows in _live_source_candidates:
        try:
            if not os.path.isfile(_source_path):
                continue
            _mtime = os.path.getmtime(_source_path)
            if _live_now_ts - _mtime > _live_max_age_sec:
                continue
            with open(_source_path, "r", encoding="utf-8-sig", errors="replace") as _fp:
                _payload = json.load(_fp)
            _items = []
            if isinstance(_payload, list):
                _items = _payload
            elif isinstance(_payload, dict):
                for _key in ("events", "data", "matches", "items"):
                    _value = _payload.get(_key)
                    if isinstance(_value, list):
                        _items = _value
                        break
                    if isinstance(_value, dict) and isinstance(_value.get("events"), list):
                        _items = _value["events"]
                        break
            for _item in _items:
                if not isinstance(_item, dict):
                    continue
                if not _is_futbol_rows and _item.get("sid") != 1:
                    continue
                if str(_item.get("s")).strip() != "1":
                    continue
                _eid_value = _item.get("i")
                if _eid_value is None:
                    _eid_value = _item.get("eid", _item.get("id"))
                if _eid_value is None:
                    continue
                _key = str(_eid_value).strip()
                if _key:
                    _live_event_by_eid[_key] = _item
            _live_source_mtime = _mtime
            break
        except Exception:
            continue

    _db_live_by_eid = {str(_row.get("eid")): _row for _row in live_rows}
    for _eid_key, _event in _live_event_by_eid.items():
        # s=1 tek basina canli mac demek degil; dakika gostergesi olmadan
        # API-only etkinlikleri (baslamamis maclar dahil) canli listeye ekleme.
        _event_dk = _event.get("min")
        if _event_dk in (None, ""):
            _event_dk = _event.get("dk", _event.get("Dk"))
        import re as _re_event_dk
        if not _re_event_dk.fullmatch(r"\\s*\\d{1,3}(?:\\+\\d{1,2})?['’]?\\s*", str(_event_dk or "")):
            if _eid_key not in _db_live_by_eid:
                continue
        _row = dict(_db_live_by_eid.get(_eid_key, {}))
        _row["eid"] = _event.get("i", _event.get("eid", _event.get("id")))
        _row["ev_sahibi"] = _event.get("hn") or _event.get("Ev") or _event.get("ev_sahibi") or _row.get("ev_sahibi") or ""
        _row["deplasman"] = _event.get("an") or _event.get("Deplasman") or _event.get("deplasman") or _row.get("deplasman") or ""
        _row["s"] = 1
        _row["son_guncelleme"] = datetime.fromtimestamp(_live_source_mtime).isoformat()
        _row["dk"] = _row.get("dk") if _row.get("dk") not in (None, "") else (_event.get("min") or _event.get("dk") or _event.get("Dk"))
        _row["skor"] = _row.get("skor") if _row.get("skor") not in (None, "") else (_event.get("score") or _event.get("skor") or _event.get("Skor") or "")
        _markets = _event.get("m") if isinstance(_event.get("m"), list) else []
        _odds = {}
        for _market in _markets:
            if not isinstance(_market, dict):
                continue
            _outcomes = _market.get("o") if isinstance(_market.get("o"), list) else []
            _by_no = {str(_o.get("no")): _o.get("odd") for _o in _outcomes if isinstance(_o, dict) and _o.get("no") is not None}
            if _market.get("t") == 4 and _market.get("st") == 4 and _market.get("sov") is None:
                _odds.update({"ms_1": _by_no.get("1"), "ms_0": _by_no.get("2"), "ms_2": _by_no.get("3")})
            elif _market.get("t") == 4 and _market.get("st") == 131:
                _odds.update({"kg_var": _by_no.get("1"), "kg_yok": _by_no.get("2")})
        for _field in ("ms_1", "ms_0", "ms_2", "kg_var", "kg_yok"):
            _event_value = _event.get(_field)
            if _event_value is None:
                _event_value = _odds.get(_field)
            if _event_value is not None:
                _row[_field] = _event_value
        _row.setdefault("adim_sayisi", 0)
        _db_live_by_eid[_eid_key] = _row

    live_rows = list(_db_live_by_eid.values())

    def _parse_dk_num_live(dk_val):
        if dk_val is None:
            return None
        s = str(dk_val).strip().upper()
        if not s or s in ("-", "?Y", "IY", "HT", "DEVRE ARASI"):
            return 45 if s in ("?Y", "IY", "HT", "DEVRE ARASI") else None
        import re as _re_dk
        s_clean = s.replace("'", "").strip()
        m = _re_dk.match(r"^(\d{1,3})(?:\+(\d{1,2}))?$", s_clean)
        if not m:
            return None
        base = int(m.group(1))
        extra = int(m.group(2)) if m.group(2) else 0
        return base + extra

    def _is_valid_skor_live(sk_val):
        if sk_val is None:
            return False
        import re as _re_sk
        return bool(_re_sk.match(r"^\s*\d+\s*-\s*\d+\s*$", str(sk_val)))

    _iy_by_eid = {}
    try:
        _h_cols_iy = {c[1] for c in cur.execute("PRAGMA table_info(oran_gecmisi)").fetchall()}
        _order_iy = "id ASC, rowid ASC" if "id" in _h_cols_iy else "rowid ASC"
        _ts_col_iy = "ts" if "ts" in _h_cols_iy else "rowid"
        _iy_first_any = {}
        for _hr in cur.execute(f"SELECT eid, dk, skor FROM oran_gecmisi ORDER BY {_ts_col_iy} ASC, {_order_iy}").fetchall():
            _eid_s = str(_hr["eid"] or "").strip()
            if not _eid_s:
                continue
            _sk_s = str(_hr["skor"] or "").strip()
            if not _is_valid_skor_live(_sk_s):
                continue
            _sk_clean = _sk_s.replace(" ", "")
            if _eid_s not in _iy_first_any:
                _iy_first_any[_eid_s] = _sk_clean
            _dk_n = _parse_dk_num_live(_hr["dk"])
            if _dk_n is not None and _dk_n <= 45:
                _iy_by_eid[_eid_s] = _sk_clean
        for _k_eid, _v_sk in _iy_first_any.items():
            _iy_by_eid.setdefault(_k_eid, _v_sk)
    except Exception:
        pass

    for _r in live_rows:
        _eid_k = str(_r.get("eid") or "")
        _ev_obj = _ev_by_eid.get(_eid_k, {})
        _t_meta, _u_meta, _l_meta = _exor_ev_meta(_ev_obj, _r)
        _t_cur = str(_r.get("tarih") or _r.get("mac_tarihi") or "").strip()
        _u_cur = str(_r.get("ulke") or "").strip()
        _l_cur = str(_r.get("lig") or "").strip()
        _r["tarih"] = _t_cur if (_t_cur and _t_cur != "-") else (_t_meta if (_t_meta and _t_meta != "-") else (_exor_get_fo_tarih().get(_eid_k) or "-"))
        _r["ulke"] = _u_cur if (_u_cur and _u_cur != "-") else (_u_meta or "-")
        _r["lig"] = _l_cur if (_l_cur and _l_cur != "-") else (_l_meta or "-")
        _iy_val = _iy_by_eid.get(_eid_k, "")
        if not _iy_val:
            _cur_dk_n = _parse_dk_num_live(_r.get("dk"))
            _cur_sk_s = str(_r.get("skor") or "").strip()
            if _cur_dk_n is not None and _cur_dk_n <= 45 and _is_valid_skor_live(_cur_sk_s):
                _iy_val = _cur_sk_s.replace(" ", "")
        _r["iy_skor"] = _resolve_iy_skor_from_history(cur, _eid_k, _r.get("dk"), locals().get("_iy_val") or _r.get("iy_skor"))


    import re as _re_dk
    def _parse_dk_key(dk_val):
        if dk_val is None:
            return None
        s = str(dk_val).strip().lower().replace("'", "")
        if not s or s in {"-", "iy", "ms", "ft", "bitti"}:
            return None
        m = _re_dk.match(r"^(\d{1,3})(?:\+(\d{1,2}))?$", s)
        if not m:
            return None
        base = int(m.group(1))
        extra = int(m.group(2)) if m.group(2) else 0
        if base <= 0:
            return None
        if base > 90 or extra > 0:
            return ("90+", 90 + extra)
        return (str(base), base)

    live_eids = [r["eid"] for r in live_rows if r.get("eid") is not None]
    dk_by_eid = {e: {} for e in live_eids}
    hist_rows = []
    if live_eids:
        _h_conn = sqlite3.connect(DB_PATH)
        _h_conn.row_factory = sqlite3.Row
        try:
            ph = ",".join("?" for _ in live_eids)
            hist_rows = _h_conn.execute(f"""
                SELECT eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
                FROM oran_gecmisi
                WHERE eid IN ({ph})
                ORDER BY id ASC, rowid ASC
            """, live_eids).fetchall()
        finally:
            _h_conn.close()
        for hr in hist_rows:
            k_info = _parse_dk_key(hr["dk"])
            if not k_info:
                continue
            col_key, _ = k_info
            e_id = hr["eid"]
            cur_slot = dk_by_eid[e_id].get(col_key, {})
            dk_by_eid[e_id][col_key] = {
                "dk": col_key,
                "skor": hr["skor"] if hr["skor"] not in (None, "") else cur_slot.get("skor"),
                "ms_1": hr["ms_1"] if hr["ms_1"] is not None else cur_slot.get("ms_1"),
                "ms_0": hr["ms_0"] if hr["ms_0"] is not None else cur_slot.get("ms_0"),
                "ms_2": hr["ms_2"] if hr["ms_2"] is not None else cur_slot.get("ms_2"),
                "kg_var": hr["kg_var"] if hr["kg_var"] is not None else cur_slot.get("kg_var"),
                "kg_yok": hr["kg_yok"] if hr["kg_yok"] is not None else cur_slot.get("kg_yok"),
            }

    for r in live_rows:
        e_id = r["eid"]
        m_map = dk_by_eid.get(e_id, {})
        cur_k = _parse_dk_key(r.get("dk"))
        if cur_k:
            c_key, _ = cur_k
            cur_slot = m_map.get(c_key, {})
            m_map[c_key] = {
                "dk": c_key,
                "skor": r.get("skor") if r.get("skor") not in (None, "") else cur_slot.get("skor"),
                "ms_1": r.get("ms_1") if r.get("ms_1") is not None else cur_slot.get("ms_1"),
                "ms_0": r.get("ms_0") if r.get("ms_0") is not None else cur_slot.get("ms_0"),
                "ms_2": r.get("ms_2") if r.get("ms_2") is not None else cur_slot.get("ms_2"),
                "kg_var": r.get("kg_var") if r.get("kg_var") is not None else cur_slot.get("kg_var"),
                "kg_yok": r.get("kg_yok") if r.get("kg_yok") is not None else cur_slot.get("kg_yok"),
            }
        r["dk_matrix"] = m_map
    return live_rows, timeline
def build_matrix_csv(eid, match_label, timeline, show_kg=True):
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")

    def _fmt_c(v):
        if v is None or v == "":
            return ""
        return str(v).replace(".", ",")

    headers = ["eid", "Mac", "Adim_Sayisi", "Son_Skor"]
    values = [eid, match_label, len(timeline), timeline[-1]["skor"] if timeline else ""]

    for idx, step in enumerate(timeline, 1):
        dk_val = step.get("dk")
        dk_tag = f"Dk{dk_val}" if dk_val is not None and str(dk_val).strip() != "" else f"Adim{idx}"
        prefix = f"{dk_tag}_#{idx}"
        headers.extend([f"{prefix}_1", f"{prefix}_0", f"{prefix}_2"])
        values.extend([
            _fmt_c(step.get("ms_1")),
            _fmt_c(step.get("ms_0")),
            _fmt_c(step.get("ms_2")),
        ])
        if show_kg:
            headers.extend([f"{prefix}_KGV", f"{prefix}_KGY"])
            values.extend([
                _fmt_c(step.get("kg_var")),
                _fmt_c(step.get("kg_yok")),
            ])

    writer.writerow(headers)
    writer.writerow(values)
    return buf.getvalue()


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>İddaa Bülten & Canlı Oran Matrisi</title>
<style>
  :root {
    --bg: #0f172a;
    --panel: #1e293b;
    --panel2: #162033;
    --grp: #172554;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --border: #334155;
    --accent: #38bdf8;
    --live: #15803d;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: Inter, Segoe UI, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: 14px 20px;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
  }
  .tabs { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  button, select {
    background: var(--panel2);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 8px 12px;
    border-radius: 6px;
    cursor: pointer;
    font-weight: 600;
  }
  button.active {
    background: var(--accent);
    color: #082f49;
    border-color: var(--accent);
  }
  button.auto-on {
    background: var(--live);
    color: #ffffff;
    border-color: #22c55e;
  }
  button:hover { filter: brightness(1.08); }
  .container { padding: 16px 20px; display: flex; flex-direction: column; gap: 18px; }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px;
  }
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    margin-bottom: 12px;
  }
  input[type="text"] {
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 7px 10px;
    border-radius: 6px;
    min-width: 240px;
  }
  .table-wrap { overflow-x: auto; }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }
  th, td {
    padding: 7px 9px;
    border: 1px solid var(--border);
    text-align: center;
    white-space: nowrap;
  }
  td.left, th.left { text-align: left; }
  th { background: var(--panel2); color: var(--accent); position: sticky; top: 0; }
  th.grp-hdr { background: var(--grp); color: #bae6fd; }
  tr:hover td { background: rgba(56, 189, 248, 0.06); }
  .clickable { cursor: pointer; }
  .up { color: #4ade80; font-weight: 700; }
  .down { color: #f87171; font-weight: 700; }
  .sig-alert { color: #fde047; font-weight: 700; }
  .sig-ask { color: #94a3b8; font-weight: 600; }
  .muted { color: var(--muted); font-size: 12px; }
  .status-box { font-size: 12px; color: #93c5fd; }
/* Canli Oran Matrisi Renklendirme */
#matrixHead th.mtx-fixed-grp,
#matrixHead th.mtx-fixed-sub {
  background-color: #1B2744 !important;
  color: #F1F5F9 !important;
  border-color: #2A3B63 !important;
}
#matrixHead th.mtx-grp.mtx-grp-a {
  background-color: #1E2D52 !important;
  color: #93C5FD !important;
  border-left: 2px solid #3B82F6 !important;
}
#matrixHead th.mtx-grp.mtx-grp-b {
  background-color: #17233E !important;
  color: #A5B4FC !important;
  border-left: 2px solid #6366F1 !important;
}
#matrixHead th.mtx-sub.mtx-grp-a {
  background-color: #182442 !important;
  color: #CBD5E1 !important;
}
#matrixHead th.mtx-sub.mtx-grp-b {
  background-color: #131D34 !important;
  color: #94A3B8 !important;
}
#matrixHead th.m-1 { color: #7DD3FC !important; }
#matrixHead th.m-0 { color: #FDE68A !important; }
#matrixHead th.m-2 { color: #FDBA74 !important; }
#matrixHead th.m-kgv { color: #6EE7B7 !important; }
#matrixHead th.m-kgy { color: #FDA4AF !important; }
#matrixHead th.mtx-step-start,
#matrixBody td.mtx-step-start {
  border-left: 2px solid #2C3E66 !important;
}
#matrixBody td.mtx-cell-fixed {
  background-color: #18233C !important;
  color: #E6EBF5 !important;
  font-weight: 600;
}
#matrixBody td.mtx-cell-stepcnt {
  background-color: #1B2846 !important;
  color: #93C5FD !important;
  font-weight: 700;
}
#matrixBody td.mtx-cell-skor {
  background-color: #241928 !important;
  color: #E05252 !important;
  font-weight: 700;
}
#matrixBody td.mtx-cell.mtx-grp-a {
  background-color: #161F36 !important;
}
#matrixBody td.mtx-cell.mtx-grp-b {
  background-color: #121A2E !important;
}
#matrixBody td.mtx-cell.m-1 {
  box-shadow: inset 0 -2px 0 rgba(125, 211, 252, 0.18);
}
#matrixBody td.mtx-cell.m-0 {
  box-shadow: inset 0 -2px 0 rgba(253, 230, 138, 0.16);
}
#matrixBody td.mtx-cell.m-2 {
  box-shadow: inset 0 -2px 0 rgba(253, 186, 116, 0.18);
}
#matrixBody td.mtx-cell.m-kgv {
  box-shadow: inset 0 -2px 0 rgba(110, 231, 183, 0.20);
}
#matrixBody td.mtx-cell.m-kgy {
  box-shadow: inset 0 -2px 0 rgba(253, 164, 175, 0.20);
}
/* Poppins Yazı Tipi Standardizasyonu */
html, body, button, input, select, textarea, table, th, td, div, span {
  font-family: 'Poppins', 'Segoe UI', system-ui, -apple-system, sans-serif !important;
}
#matrixTable, #matrixHead, #matrixBody, .odd-val, .live-dk, .live-skor {
  font-variant-numeric: tabular-nums;
}
#canliBody tr.secili-satir,
#canliBody tr.secili-satir:nth-child(even),
#canliBody tr.secili-satir:hover {
  background-color: #2B3A67 !important;
  box-shadow: inset 4px 0 0 #F59E0B !important;
}
#canliBody tr.secili-satir td {
  background-color: #2B3A67 !important;
}
#macAraInput {
  background-color: #0F172A !important;
  color: #E6EBF5 !important;
  border: 1px solid #2B3A67 !important;
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 13px;
  min-width: 230px;
  margin-left: 8px;
}
#macAraTemizle {
  margin-left: 4px;
}
#canliBody tr.mac-gizli {
  display: none !important;
}
#bultenBody tr.bulten-gizli {
  display: none !important;
}

  .table-wrap { width: 100%; max-width: 100%; overflow-x: auto; }
  table { width: 100%; table-layout: auto; border-collapse: collapse; }
  th, td { padding: 4px 6px; font-size: 12px; white-space: nowrap; }
  th:not(.left), td:not(.left) { width: 1%; }
  th.left, td.left { width: auto; white-space: nowrap; }

</style>
<style id="exor-navy-theme">
:root {
  --bg-main: #10172A;
  --bg-surface: #161F36;
  --bg-elevated: #1F2A44;
  --border-subtle: #1F2A44;
  --text-primary: #E6EBF5;
  --text-muted: #8D99AE;
  --up-green: #2ECC71;
  --down-red: #E74C3C;
  --live-red: #E05252;
}
body, .app, .container, .main-panel {
  background-color: #10172A !important;
  color: #E6EBF5 !important;
}
header, .topbar, .navbar, .panel-header, .section-header, th {
  background-color: #161F36 !important;
  color: #E6EBF5 !important;
  border-color: #1F2A44 !important;
}
tr, .match-row, .card, .box, .matrix-wrap, input, select, button {
  border-color: #1F2A44 !important;
}
tbody tr {
  background-color: #161F36 !important;
  color: #E6EBF5 !important;
}
tbody tr:nth-child(even) {
  background-color: #131B2E !important;
}
tbody tr:hover, .clickable:hover {
  background-color: #1F2A44 !important;
}
.muted, .sub, .hint, label, small {
  color: #8D99AE !important;
}
.up, .rise, .oran-up, .diff-up {
  color: #2ECC71 !important;
  font-weight: 600;
}
.down, .fall, .oran-down, .diff-down {
  color: #E74C3C !important;
  font-weight: 600;
}
.live-dk, .live-skor, .dk, .dakika, .skor, .score, .live-clock, .live-score {
  color: #E05252 !important;
  font-weight: 700;
}
#canliBody tr td:nth-child(2),
#canliBody tr td:nth-child(3) {
  color: #E05252 !important;
  font-weight: 700;
}
</style>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&subset=latin,latin-ext&display=swap" rel="stylesheet">
</head>
<body>
<header>
  <div>
    <strong>İDDAA CANLI & BÜLTEN PANELİ</strong>
    <span class="muted" id="metaInfo">Yükleniyor...</span>
  </div>
  <div class="tabs">
    <button id="tabBulten" class="active" onclick="switchTab('bulten')">Bülten</button>
    <button id="tabCanli" onclick="switchTab('canli')">Canlı</button>
    <button id="btnAuto" onclick="toggleAuto()">Oto Güncelle: KAPALI</button>
    <button id="btnDom" onclick="toggleDom()" class="auto-on">DOM Skor: AÇIK</button>
    <select id="autoInterval" onchange="changeInterval()">
      <option value="10">10 sn</option>
      <option value="20">20 sn</option>
      <option value="30" selected>30 sn</option>
      <option value="60">60 sn</option>
    </select>
    <button onclick="refreshAll()">Veriyi Yenile</button>
    <button id="btnSync" onclick="runSync()">Şimdi Çek & İşle</button>
  </div>
</header>

<div class="container">
  <div id="statusMsg" class="status-box"></div>

  <div id="secBulten" class="card">
    <div class="toolbar">
      <h3 style="margin:0;">Bülten Maçları (Futbol)</h3>
      <input type="text" id="bultenSearch" placeholder="Takım veya eid ara..." oninput="renderBulten()" />
      <label class="muted"><input type="checkbox" id="onlyMarket" onchange="renderBulten()" /> Sadece oranı açılanlar</label>
    </div>
    <div class="table-wrap" style="max-height: 460px; overflow-y: auto;">
      <table>
        <thead>
          <tr>
            <th>eid</th><th>Durum</th><th>Tarih</th><th>Ülke</th><th>Lig</th><th class="left">Ev Sahibi</th><th class="left">Deplasman</th>
            <th>MS 1</th><th>MS 0</th><th>MS 2</th><th>KG Var</th><th>KG Yok</th><th>Market</th>
          </tr>
        </thead>
        <tbody id="bultenBody"></tbody>
      </table>
    </div>
  </div>

  <div id="secCanli" class="card" style="display:none;">
    <div class="toolbar">
      <h3 style="margin:0;">Canlı Maçlar</h3>
      <label class="muted"><input type="checkbox" id="onlySignal" onchange="renderCanli()" /> Sadece sinyal verenler</label>
      <input type="text" id="macAraInput" placeholder="Takım veya skor ara (örn. Granada, 1-1)..." />
      <button type="button" id="macAraTemizle">Temizle</button>
      <span class="muted">Satıra tıklayarak alttaki sade Excel tek-satır oran matrisini açabilirsin.</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>eid</th><th>Tarih</th><th>Ülke</th><th>Lig</th><th class="left">Ev Sahibi</th><th class="left">Deplasman</th><th>Dk</th><th>İySkor</th><th>Skor</th><th>MS 1</th><th>MS 0</th><th>MS 2</th><th>KG Var</th><th>KG Yok</th><th>Sinyal</th><th>Adım</th>
          </tr>
        </thead>
        <tbody id="canliBody"></tbody>
      </table>
    </div>
  </div>

  <div class="card">
    <div class="toolbar">
      <h3 style="margin:0;">Canlı Oran Matrisi — Tek Satır Excel Görünümü</h3>
      <span id="selectedMatchTitle" class="muted">Maç seçilmedi</span>
      <label class="muted"><input type="checkbox" id="showKgCols" onchange="renderMatrix()" /> KGV / KGY sütunlarını da göster</label>
      <button onclick="downloadCsv()">CSV İndir (;)</button>
      <button onclick="copyTsv()">Excel'e Kopyala</button>
    </div>
    <div class="table-wrap">
      <table>
        <thead id="matrixHead"></thead>
        <tbody id="matrixBody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
let bultenData = [];
let canliData = [];
let selectedEid = null;
let selectedLabel = "";
let currentTimeline = [];
let pollTimer = null;

function switchTab(tab) {
  document.getElementById("tabBulten").classList.toggle("active", tab === "bulten");
  document.getElementById("tabCanli").classList.toggle("active", tab === "canli");
  document.getElementById("secBulten").style.display = tab === "bulten" ? "" : "none";
  document.getElementById("secCanli").style.display = tab === "canli" ? "" : "none";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[ch]);
}

function fmtOdd(val, prevVal) {
  if (val === null || val === undefined || val === "") return "-";
  const num = Number(val);
  if (Number.isNaN(num)) return escapeHtml(val);
  let cls = "";
  let arrow = "";
  if (prevVal !== null && prevVal !== undefined && !Number.isNaN(Number(prevVal))) {
    if (num > Number(prevVal)) { cls = "up"; arrow = " \u2191"; }
    else if (num < Number(prevVal)) { cls = "down"; arrow = " \u2193"; }
  }
  return `<span class="${cls}">${num.toFixed(2)}${arrow}</span>`;
}

function fmtSignal(sig) {
  if (!sig || sig === "-") return "-";
  if (sig === "ASKI") return `<span class="sig-ask">ASKI</span>`;
  return `<span class="sig-alert">${escapeHtml(sig)}</span>`;
}

function renderBulten() {
  const q = document.getElementById("bultenSearch").value.trim().toLowerCase();
  const onlyM = document.getElementById("onlyMarket").checked;
  const rows = bultenData.filter(r => {
    if (onlyM && r.ms_1 == null && r.ms_0 == null && r.ms_2 == null) return false;
    if (!q) return true;
    return String(r.eid).includes(q) || String(r.ev || "").toLowerCase().includes(q) || String(r.deplasman || "").toLowerCase().includes(q);
  });

  document.getElementById("bultenBody").innerHTML = rows.map(r => {
    const lbl = `${r.ev_sahibi || r.ev || ""} vs ${r.deplasman || ""}`;
    const tar = r.tarih || r.mac_tarihi || "-";
    const ulke = r.ulke || "-";
    const lig = r.lig || "-";
    return `
      <tr class="clickable" data-eid="${escapeHtml(r.eid)}" data-label="${escapeHtml(lbl)}">
        <td>${escapeHtml(r.eid)}</td>
        <td>${r.s === 1 ? "CANLI" : "BÜLTEN"}</td>
        <td>${escapeHtml(tar)}</td>
        <td>${escapeHtml(ulke)}</td>
        <td class="left">${escapeHtml(lig)}</td>
        <td class="left">${escapeHtml(r.ev_sahibi || r.ev || "-")}</td>
        <td class="left">${escapeHtml(r.deplasman || "-")}</td>
        <td>${fmtOdd(r.ms_1)}</td>
        <td>${fmtOdd(r.ms_0)}</td>
        <td>${fmtOdd(r.ms_2)}</td>
        <td>${fmtOdd(r.kg_var)}</td>
        <td>${fmtOdd(r.kg_yok)}</td>
        <td>${escapeHtml(r.market_sayisi ?? 0)}</td>
      </tr>
    `;
  }).join("");
}

function renderCanli() {
  const onlySig = document.getElementById("onlySignal").checked;
  const rows = canliData.filter(r => {
    const sig = String(r.sinyal || "").trim();
    const hasActiveData = (
      (r.dk !== null && r.dk !== undefined && r.dk !== "") ||
      (r.skor && String(r.skor).trim() !== "" && String(r.skor).trim() !== "-") ||
      r.ms_1 !== null || r.ms_0 !== null || r.ms_2 !== null
    );
    if (!onlySig) return true;
    return hasActiveData && sig && sig !== "-" && sig.toUpperCase() !== "ASKI";
  });

  document.getElementById("canliBody").innerHTML = rows.map(r => {
    const lbl = `${r.ev_sahibi || r.ev || ""} vs ${r.deplasman || ""}`;
    return `
      <tr class="clickable" data-eid="${escapeHtml(r.eid)}" data-label="${escapeHtml(lbl)}">
        <td style="color:#3cccff;">${escapeHtml(r.eid)}</td>
        <td style="color:#3cccff;">${escapeHtml(r.tarih || r.mac_tarihi || "-")}</td>
        <td style="color:#3cccff;">${escapeHtml(r.ulke || "-")}</td>
        <td style="color:#3cccff;">${escapeHtml(r.lig || "-")}</td>
        <td class="left" style="color:#3cccff;">${escapeHtml(r.ev_sahibi || r.ev || "-")}</td>
        <td class="left" style="color:#3cccff;">${escapeHtml(r.deplasman || "-")}</td>
        <td class="live-dk">${escapeHtml(r.dk ?? "-")}</td>
        <td>${escapeHtml(r.iy_skor || "-")}</td>
        <td class="live-skor">${escapeHtml(r.skor || "-")}</td>
        <td>${fmtOdd(r.ms_1, r.prev_ms_1 ?? r.onceki_ms_1 ?? null)}</td>
        <td>${fmtOdd(r.ms_0, r.prev_ms_0 ?? r.onceki_ms_0 ?? null)}</td>
        <td>${fmtOdd(r.ms_2, r.prev_ms_2 ?? r.onceki_ms_2 ?? null)}</td>
        <td>${fmtOdd(r.kg_var, r.prev_kg_var ?? r.onceki_kg_var ?? null)}</td>
        <td>${fmtOdd(r.kg_yok, r.prev_kg_yok ?? r.onceki_kg_yok ?? null)}</td>
        <td>${fmtSignal(r.sinyal)}</td>
        <td>${escapeHtml(r.adim_sayisi ?? 0)}</td>
      </tr>
    `;
  }).join("");
}

let selectedIySkor = "";
function getIyFromTable(eid) {
  try {
    const body = document.getElementById("canliBody");
    if (!body) return "";
    for (const tr of body.querySelectorAll("tr")) {
      const tds = tr.querySelectorAll("td");
      if (tds.length > 7 && tds[0].textContent.trim() === String(eid)) {
        const val = tds[7].textContent.trim();
        if (val && val !== "-") return val;
      }
    }
  } catch (e) {}
  return "";
}
function getIyFromTimeline(tl) {
  if (!Array.isArray(tl)) return "";
  for (const st of tl) {
    if (!st) continue;
    const dk = String(st.dk ?? "").trim().toUpperCase();
    const num = parseInt(dk, 10);
    if (dk === "IY" || dk === "?Y" || (!Number.isNaN(num) && num >= 45)) {
      const sk = String(st.skor ?? "").trim();
      if (sk && sk !== "-") return sk;
    }
  }
  return "";
}
async function selectMatch(eid, label) {
  selectedEid = eid;
  selectedLabel = label;
  selectedIySkor = getIyFromTable(eid);
  document.getElementById("selectedMatchTitle").textContent = `eid=${eid} ? ${label}`;
  const res = await fetch(`/api/state?eid=${eid}`);
  const data = await res.json();
  if (data && data.iy_skor && String(data.iy_skor).trim() !== "" && String(data.iy_skor).trim() !== "-") {
    selectedIySkor = String(data.iy_skor).trim();
  }
  currentTimeline = data.timeline || [];
  if (!selectedIySkor) {
    const tlIy = getIyFromTimeline(currentTimeline);
    if (tlIy) selectedIySkor = tlIy;
  }
  renderMatrix();
}

document.getElementById("bultenBody").addEventListener("click", event => {
  const row = event.target.closest("tr[data-eid]");
  if (row) selectMatch(Number(row.dataset.eid), row.dataset.label || "");
});
document.getElementById("canliBody").addEventListener("click", event => {
  const row = event.target.closest("tr[data-eid]");
  if (row) selectMatch(Number(row.dataset.eid), row.dataset.label || "");
});

function getMatrixDkCols(rows) {
  const cols = [];
  for (let d = 1; d <= 90; d++) cols.push(String(d));
  const hasExtra = (rows || []).some(r => r && r.dk_matrix && Object.prototype.hasOwnProperty.call(r.dk_matrix, "90+"));
  if (hasExtra) cols.push("90+");
  return cols;
}

function renderMatrix() {
  const thead = document.getElementById("matrixHead");
  const tbody = document.getElementById("matrixBody");
  const showKgEl = document.getElementById("showKgCols");
  const showKg = showKgEl ? !!showKgEl.checked : true;
  const rows = Array.isArray(canliData) ? canliData : [];

  if (!thead || !tbody) return;

  if (!rows.length) {
    thead.innerHTML = "<tr><th>Bilgi</th></tr>";
    tbody.innerHTML = "<tr><td>Aktif canl\u0131 ma\u00e7 bulunamad\u0131.</td></tr>";
    return;
  }

  const dkCols = getMatrixDkCols(rows);
  const subCols = showKg ? ["1", "0", "2", "KGV", "KGY"] : ["1", "0", "2"];
  const colClassMap = { "1": "m-1", "0": "m-0", "2": "m-2", "KGV": "m-kgv", "KGY": "m-kgy" };

  let grpRow = `<tr><th class="mtx-fixed-grp" colspan="9">Ma\u00e7 Bilgileri</th>`;
  let subRow = `<tr>`
    + `<th class="mtx-fixed-sub">eid</th>`
    + `<th class="mtx-fixed-sub">tarih</th>`
    + `<th class="mtx-fixed-sub">\u00fclke</th>`
    + `<th class="mtx-fixed-sub">lig</th>`
    + `<th class="left mtx-fixed-sub">evsahibi</th>`
    + `<th class="left mtx-fixed-sub">deplasman</th>`
    + `<th class="mtx-fixed-sub">iyskor</th>`
    + `<th class="mtx-fixed-sub">msskor</th>`
    + `<th class="mtx-fixed-sub">dk</th>`;

  dkCols.forEach((dkKey, idx) => {
    const grpTone = idx % 2 === 0 ? "mtx-grp-a" : "mtx-grp-b";
    const lbl = dkKey === "90+" ? "Dk90+" : `+Dk${dkKey}`;
    grpRow += `<th class="grp-hdr mtx-grp ${grpTone}" colspan="${subCols.length}">${lbl}</th>`;
    subCols.forEach((sc, sIdx) => {
      const boundCls = sIdx === 0 ? " mtx-step-start" : "";
      subRow += `<th class="mtx-sub ${colClassMap[sc] || ""} ${grpTone}${boundCls}">${sc}</th>`;
    });
  });

  grpRow += "</tr>";
  subRow += "</tr>";

  const safeFmt = (val, prevVal) => {
    try {
      if (typeof fmtOdd === "function") return fmtOdd(val, prevVal);
    } catch (e) {}
    return (val === null || val === undefined || val === "") ? "-" : escapeHtml(val);
  };

  const bodyHtml = rows.map(r => {
    const mMap = r.dk_matrix || {};
    const tarihVal = r.tarih || r.mac_tarihi || "-";
    const ulkeVal = r.ulke || "-";
    const ligVal = r.lig || "-";
    const evVal = r.ev_sahibi || r.ev || "-";
    const depVal = r.deplasman || "-";
    const iyVal = r.iy_skor || "-";
    const msSkorVal = r.skor || "-";
    const dkVal = (r.dk !== null && r.dk !== undefined && r.dk !== "") ? r.dk : "-";

    let rowHtml = `<tr>`
      + `<td class="mtx-cell-fixed">${escapeHtml(r.eid ?? "-")}</td>`
      + `<td class="mtx-cell-fixed">${escapeHtml(tarihVal)}</td>`
      + `<td class="mtx-cell-fixed">${escapeHtml(ulkeVal)}</td>`
      + `<td class="mtx-cell-fixed">${escapeHtml(ligVal)}</td>`
      + `<td class="left mtx-cell-fixed">${escapeHtml(evVal)}</td>`
      + `<td class="left mtx-cell-fixed">${escapeHtml(depVal)}</td>`
      + `<td class="mtx-cell-fixed">${escapeHtml(iyVal)}</td>`
      + `<td class="mtx-cell-skor live-skor">${escapeHtml(msSkorVal)}</td>`
      + `<td class="mtx-cell-stepcnt live-dk">${escapeHtml(dkVal)}</td>`;

    let prevSlot = null;
    dkCols.forEach((dkKey, idx) => {
      const grpTone = idx % 2 === 0 ? "mtx-grp-a" : "mtx-grp-b";
      const slot = mMap[dkKey] || null;
      const v1 = slot ? slot.ms_1 : null;
      const v0 = slot ? slot.ms_0 : null;
      const v2 = slot ? slot.ms_2 : null;
      const vKgv = slot ? slot.kg_var : null;
      const vKgy = slot ? slot.kg_yok : null;

      rowHtml += `<td class="mtx-cell m-1 ${grpTone} mtx-step-start">${safeFmt(v1, prevSlot ? prevSlot.ms_1 : null)}</td>`;
      rowHtml += `<td class="mtx-cell m-0 ${grpTone}">${safeFmt(v0, prevSlot ? prevSlot.ms_0 : null)}</td>`;
      rowHtml += `<td class="mtx-cell m-2 ${grpTone}">${safeFmt(v2, prevSlot ? prevSlot.ms_2 : null)}</td>`;
      if (showKg) {
        rowHtml += `<td class="mtx-cell m-kgv ${grpTone}">${safeFmt(vKgv, prevSlot ? prevSlot.kg_var : null)}</td>`;
        rowHtml += `<td class="mtx-cell m-kgy ${grpTone}">${safeFmt(vKgy, prevSlot ? prevSlot.kg_yok : null)}</td>`;
      }
      if (slot) prevSlot = slot;
    });

    rowHtml += "</tr>";
    return rowHtml;
  }).join("");

  thead.innerHTML = grpRow + subRow;
  tbody.innerHTML = bodyHtml;
}

function buildAllMatrixRows(showKg) {
  const rows = Array.isArray(canliData) ? canliData : [];
  const dkCols = getMatrixDkCols(rows);
  const hdr = ["eid", "tarih", "\u00fclke", "lig", "evsahibi", "deplasman", "iyskor", "msskor", "dk"];
  dkCols.forEach(dkKey => {
    const pfx = dkKey === "90+" ? "Dk90+" : `Dk${dkKey}`;
    hdr.push(`${pfx}_1`, `${pfx}_0`, `${pfx}_2`);
    if (showKg) hdr.push(`${pfx}_KGV`, `${pfx}_KGY`);
  });

  const fmtCell = (v) => (v === null || v === undefined || v === "") ? "" : String(v).replace(".", ",");
  const out = [hdr];

  rows.forEach(r => {
    const mMap = r.dk_matrix || {};
    const line = [
      r.eid ?? "",
      r.tarih || r.mac_tarihi || "",
      r.ulke || "",
      r.lig || "",
      r.ev_sahibi || r.ev || "",
      r.deplasman || "",
      r.iy_skor || "",
      r.skor || "",
      r.dk ?? ""
    ];
    dkCols.forEach(dkKey => {
      const slot = mMap[dkKey] || {};
      line.push(fmtCell(slot.ms_1), fmtCell(slot.ms_0), fmtCell(slot.ms_2));
      if (showKg) line.push(fmtCell(slot.kg_var), fmtCell(slot.kg_yok));
    });
    out.push(line);
  });

  return out;
}

function downloadCsv() {
  const showKgEl = document.getElementById("showKgCols");
  const showKg = showKgEl ? !!showKgEl.checked : true;
  const grid = buildAllMatrixRows(showKg);
  const csv = grid.map(r => r.map(c => `"${String(c ?? "").replace(/"/g, '""')}"`).join(";")).join("\r\n");
  const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "canli_oran_matrisi_1dk.csv";
  a.click();
  URL.revokeObjectURL(url);
  const st = document.getElementById("statusMsg");
  if (st) st.textContent = "CSV indirildi (her ma\u00e7 tek sat\u0131r).";
}

async function copyTsv() {
  const showKgEl = document.getElementById("showKgCols");
  const showKg = showKgEl ? !!showKgEl.checked : true;
  const grid = buildAllMatrixRows(showKg);
  const tsv = grid.map(r => r.join("\t")).join("\n");
  try {
    await navigator.clipboard.writeText(tsv);
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = tsv;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
  }
  const st = document.getElementById("statusMsg");
  if (st) st.textContent = "T\u00fcm canl\u0131 ma\u00e7lar tek sat\u0131r matris olarak kopyaland\u0131.";
}

async function refreshAll() {
  const qEid = selectedEid ? `?eid=${selectedEid}` : "";
  const res = await fetch(`/api/state${qEid}`);
  const data = await res.json();
  bultenData = data.bulletin || [];
  canliData = data.live || [];
  const activeLiveCount = canliData.filter(r => (
    (r.dk !== null && r.dk !== undefined && String(r.dk).trim() !== "" && String(r.dk).trim() !== "-") ||
    (r.skor && String(r.skor).trim() !== "" && String(r.skor).trim() !== "-") ||
    r.ms_1 !== null || r.ms_0 !== null || r.ms_2 !== null
  )).length;
  document.getElementById("metaInfo").textContent = ` | Bülten: ${bultenData.length} maç | Canlı: ${activeLiveCount} maç`;
  renderBulten();
  renderCanli();
  renderMatrix();
  if (data.auto) syncAutoUi(data.auto);
  if (selectedEid) {
    currentTimeline = data.timeline || [];
    renderMatrix();
  } else if (canliData.length) {
    selectMatch(canliData[0].eid, `${canliData[0].ev_sahibi || canliData[0].ev || ""} vs ${canliData[0].deplasman || ""}`);
  }
}

async function runSync() {
  const statusEl = document.getElementById("statusMsg");
  const button = document.getElementById("btnSync");
  if (button) button.disabled = true;
  statusEl.textContent = "Bülten, canlı futbol DOM skorları ve SQLite işleniyor...";
  try {
    const res = await fetch("/api/sync", { method: "POST" });
    const out = await res.json();
    if (!res.ok) throw new Error(out.message || ("HTTP " + res.status));
    statusEl.textContent = out.message || "Tamamlandı.";
    await refreshAll();
  } catch (err) {
    statusEl.textContent = "Senkronizasyon hatası: " + (err && err.message ? err.message : String(err));
  } finally {
    if (button) button.disabled = false;
  }
}

function syncAutoUi(auto) {
  if (!auto) return;
  const enabled = Boolean(auto.enabled);
  const domEnabled = Boolean(auto.dom_score_enabled);
  const interval = Number(auto.interval_sec || 30);

  const btnAuto = document.getElementById("btnAuto");
  if (btnAuto) {
    btnAuto.textContent = enabled ? "Oto Güncelle: AÇIK" : "Oto Güncelle: KAPALI";
    btnAuto.classList.toggle("auto-on", enabled);
  }

  const btnDom = document.getElementById("btnDom");
  if (btnDom) {
    btnDom.textContent = domEnabled ? "DOM Skor: A\u00c7IK" : "DOM Skor: KAPALI";
    btnDom.classList.toggle("auto-on", domEnabled);
  }

  const sel = document.getElementById("autoInterval");
  if (sel && [10, 20, 30, 60].includes(interval)) {
    sel.value = String(interval);
  }

  const statusEl = document.getElementById("statusMsg");
  if (statusEl && enabled) {
    const runState = auto.running ? "\u00c7al\u0131\u015f\u0131yor..." : "Bekliyor";
    const lastInfo = auto.last_run ? ` | Son: ${auto.last_run}` : "";
    const msgInfo = auto.last_message ? ` | ${auto.last_message}` : "";
    statusEl.textContent = `Oto Güncelle AÇIK (${interval} sn) ? ${runState}${lastInfo}${msgInfo}`;
  }
}

async function toggleAuto() {
  const curEnabled = document.getElementById("btnAuto").classList.contains("auto-on");
  const interval = Number(document.getElementById("autoInterval").value || 30);
  const domEnabled = document.getElementById("btnDom").classList.contains("auto-on");
  const res = await fetch("/api/auto", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: !curEnabled, interval_sec: interval, dom_score_enabled: domEnabled }),
  });
  const out = await res.json();
  if (out.auto) syncAutoUi(out.auto);
  if (!curEnabled) {
    await refreshAll();
  }
}

async function toggleDom() {
  const curDom = document.getElementById("btnDom").classList.contains("auto-on");
  const curEnabled = document.getElementById("btnAuto").classList.contains("auto-on");
  const interval = Number(document.getElementById("autoInterval").value || 30);
  const res = await fetch("/api/auto", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: curEnabled, interval_sec: interval, dom_score_enabled: !curDom }),
  });
  const out = await res.json();
  if (out.auto) syncAutoUi(out.auto);
}

async function changeInterval() {
  const interval = Number(document.getElementById("autoInterval").value || 30);
  const curEnabled = document.getElementById("btnAuto").classList.contains("auto-on");
  const domEnabled = document.getElementById("btnDom").classList.contains("auto-on");
  const res = await fetch("/api/auto", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: curEnabled, interval_sec: interval, dom_score_enabled: domEnabled }),
  });
  const out = await res.json();
  if (out.auto) syncAutoUi(out.auto);
}

refreshAll();
pollTimer = setInterval(refreshAll, 5000);
</script>
<script>
(function () {
  function boyaSeciliSatir(tr) {
    if (!tr) return;
    document.querySelectorAll("#canliBody tr.secili-satir").forEach(function (el) {
      el.classList.remove("secili-satir");
    });
    tr.classList.add("secili-satir");
  }
  document.addEventListener("click", function (e) {
    var tr = e.target && e.target.closest ? e.target.closest("#canliBody tr") : null;
    if (tr) boyaSeciliSatir(tr);
  });
})();
</script>
<script>
(function () {
  function trNorm(txt) {
    return String(txt || "")
      .replace(/\u0130/g, "i")
      .replace(/\u0131/g, "i")
      .replace(/\u011e/g, "g")
      .replace(/\u011f/g, "g")
      .replace(/\u00dc/g, "u")
      .replace(/\u00fc/g, "u")
      .replace(/\u015e/g, "s")
      .replace(/\u015f/g, "s")
      .replace(/\u00d6/g, "o")
      .replace(/\u00f6/g, "o")
      .replace(/\u00c7/g, "c")
      .replace(/\u00e7/g, "c")
      .toLowerCase()
      .trim();
  }

  function uygulaMacFiltresi() {
    var inp = document.getElementById("macAraInput");
    var tbody = document.getElementById("canliBody");
    if (!tbody) return;
    var rawQ = inp ? trNorm(inp.value) : "";
    var qNoSpace = rawQ.replace(/\s+/g, "");
    var rows = tbody.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i++) {
      var tr = rows[i];
      if (!rawQ) {
        tr.classList.remove("mac-gizli");
        continue;
      }
      var hay = trNorm(tr.innerText || tr.textContent || "");
      var hayNoSpace = hay.replace(/\s+/g, "");
      var match = (hay.indexOf(rawQ) !== -1) || (hayNoSpace.indexOf(qNoSpace) !== -1);
      tr.classList.toggle("mac-gizli", !match);
    }
  }

  function baglaFiltre() {
    var inp = document.getElementById("macAraInput");
    var btn = document.getElementById("macAraTemizle");
    if (inp && !inp.dataset.exorBound) {
      inp.dataset.exorBound = "1";
      inp.addEventListener("input", uygulaMacFiltresi);
      inp.addEventListener("keyup", uygulaMacFiltresi);
      inp.addEventListener("change", uygulaMacFiltresi);
    }
    if (btn && !btn.dataset.exorBound) {
      btn.dataset.exorBound = "1";
      btn.addEventListener("click", function () {
        if (inp) {
          inp.value = "";
          inp.focus();
        }
        uygulaMacFiltresi();
      });
    }
    var tbody = document.getElementById("canliBody");
    if (tbody && !tbody.dataset.exorObs && window.MutationObserver) {
      tbody.dataset.exorObs = "1";
      var obs = new MutationObserver(function () {
        uygulaMacFiltresi();
      });
      obs.observe(tbody, { childList: true, subtree: true });
    }
    uygulaMacFiltresi();
  }

  document.addEventListener("DOMContentLoaded", baglaFiltre);
  window.addEventListener("load", baglaFiltre);
  setInterval(baglaFiltre, 800);
})();
</script>
<script>
(function () {
  function extractEid(tr) {
    if (!tr) return "";
    var attrEid = tr.getAttribute("data-eid") || tr.dataset.eid || "";
    if (attrEid) return String(attrEid).trim();
    var firstCell = tr.querySelector("td");
    return firstCell ? String(firstCell.textContent || "").trim() : "";
  }

  function syncSelectedEid() {
    var tbody = document.getElementById("canliBody");
    if (!tbody) return;
    var currentSel = tbody.querySelector("tr.secili-satir");
    if (currentSel) {
      var found = extractEid(currentSel);
      if (found) window.__seciliEid = found;
    }
    var targetEid = window.__seciliEid || "";
    if (!targetEid) return;
    var rows = tbody.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i++) {
      var tr = rows[i];
      var rowEid = extractEid(tr);
      if (rowEid && rowEid === targetEid) {
        tr.classList.add("secili-satir");
      } else {
        tr.classList.remove("secili-satir");
      }
    }
  }

  document.addEventListener("click", function (ev) {
    var tr = ev.target && ev.target.closest ? ev.target.closest("#canliBody tr") : null;
    if (!tr) return;
    var eid = extractEid(tr);
    if (eid) {
      window.__seciliEid = eid;
    }
    setTimeout(syncSelectedEid, 0);
  });

  function hookSelectionObserver() {
    var tbody = document.getElementById("canliBody");
    if (tbody && !tbody.dataset.eidObs && window.MutationObserver) {
      tbody.dataset.eidObs = "1";
      var obs = new MutationObserver(function () {
        syncSelectedEid();
      });
      obs.observe(tbody, { childList: true, subtree: true });
    }
    syncSelectedEid();
  }

  document.addEventListener("DOMContentLoaded", hookSelectionObserver);
  window.addEventListener("load", hookSelectionObserver);
  setInterval(hookSelectionObserver, 800);
})();
</script>
<script>
(function () {
  function bNorm(txt) {
    return String(txt || "")
      .replace(/\u0130/g, "i")
      .replace(/\u0131/g, "i")
      .replace(/\u011e/g, "g")
      .replace(/\u011f/g, "g")
      .replace(/\u00dc/g, "u")
      .replace(/\u00fc/g, "u")
      .replace(/\u015e/g, "s")
      .replace(/\u015f/g, "s")
      .replace(/\u00d6/g, "o")
      .replace(/\u00f6/g, "o")
      .replace(/\u00c7/g, "c")
      .replace(/\u00e7/g, "c")
      .toLowerCase()
      .trim();
  }

  function findBultenInput() {
    var bultenBody = document.getElementById("bultenBody");
    if (!bultenBody) return null;
    var sec = bultenBody.closest(".card") || bultenBody.closest("section") || document;
    var inputs = sec.querySelectorAll("input[type='text'], input[type='search'], input:not([type])");
    for (var i = 0; i < inputs.length; i++) {
      if (inputs[i].id !== "macAraInput") {
        return inputs[i];
      }
    }
    return null;
  }

  function uygulaBultenFiltresi() {
    var tbody = document.getElementById("bultenBody");
    if (!tbody) return;
    var inp = findBultenInput();
    var q = inp ? bNorm(inp.value) : "";
    var qNoSpace = q.replace(/\s+/g, "");
    var rows = tbody.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i++) {
      var tr = rows[i];
      if (!q) {
        tr.classList.remove("bulten-gizli");
        continue;
      }
      var hay = bNorm(tr.innerText || tr.textContent || "");
      var hayNoSpace = hay.replace(/\s+/g, "");
      var match = (hay.indexOf(q) !== -1) || (hayNoSpace.indexOf(qNoSpace) !== -1);
      tr.classList.toggle("bulten-gizli", !match);
    }
  }

  function baglaBultenFiltre() {
    var inp = findBultenInput();
    if (inp && !inp.dataset.bultenBound) {
      inp.dataset.bultenBound = "1";
      inp.addEventListener("input", uygulaBultenFiltresi);
      inp.addEventListener("keyup", uygulaBultenFiltresi);
      inp.addEventListener("change", uygulaBultenFiltresi);
    }
    var tbody = document.getElementById("bultenBody");
    if (tbody && !tbody.dataset.bultenObs && window.MutationObserver) {
      tbody.dataset.bultenObs = "1";
      var obs = new MutationObserver(function () {
        uygulaBultenFiltresi();
      });
      obs.observe(tbody, { childList: true, subtree: true });
    }
    uygulaBultenFiltresi();
  }

  document.addEventListener("DOMContentLoaded", baglaBultenFiltre);
  window.addEventListener("load", baglaBultenFiltre);
  setInterval(baglaBultenFiltre, 800);
})();
</script>
<script>
(function () {
  function fmtLocalInput(d) {
    var pad = function (n) { return n < 10 ? "0" + n : "" + n; };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  function injectMatrisExportBar() {
    if (document.getElementById("matrisExportBar")) return;
    var anchor = document.getElementById("bultenBody") || document.getElementById("canliBody");
    var parentCard = anchor ? (anchor.closest(".card") || document.body) : document.body;

    var bar = document.createElement("div");
    bar.id = "matrisExportBar";
    bar.style.cssText = "display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:10px 0 12px 0;padding:8px 10px;border:1px solid #334155;border-radius:8px;background:#0f172a;color:#e2e8f0;font-size:13px;";

    var now = new Date();
    var startDef = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
    var endDef = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 0);

    bar.innerHTML =
      '<strong style="margin-right:4px;">Tarih Aral\u0131\u011f\u0131 XLSX:</strong>' +
      '<label style="display:flex;align-items:center;gap:4px;">Ba\u015flang\u0131\u00e7 <input id="xlsxStartDt" type="datetime-local" value="' + fmtLocalInput(startDef) + '" style="background:#1e293b;color:#f8fafc;border:1px solid #475569;border-radius:5px;padding:3px 6px;"></label>' +
      '<label style="display:flex;align-items:center;gap:4px;">Biti\u015f <input id="xlsxEndDt" type="datetime-local" value="' + fmtLocalInput(endDef) + '" style="background:#1e293b;color:#f8fafc;border:1px solid #475569;border-radius:5px;padding:3px 6px;"></label>' +
      '<button id="btnDownloadMatrisXlsx" type="button" style="background:#16a34a;color:#fff;border:none;border-radius:6px;padding:6px 12px;cursor:pointer;font-weight:600;">XLSX \u0130ndir</button>';

    if (parentCard.firstChild) {
      parentCard.insertBefore(bar, parentCard.firstChild);
    } else {
      document.body.insertBefore(bar, document.body.firstChild);
    }

    document.getElementById("btnDownloadMatrisXlsx").addEventListener("click", function () {
      var sVal = (document.getElementById("xlsxStartDt").value || "").replace("T", " ");
      var eVal = (document.getElementById("xlsxEndDt").value || "").replace("T", " ");
      var url = "/api/export_matris_xlsx?start=" + encodeURIComponent(sVal) + "&end=" + encodeURIComponent(eVal);
      window.location.href = url;
    });
  }

  document.addEventListener("DOMContentLoaded", injectMatrisExportBar);
  window.addEventListener("load", injectMatrisExportBar);
  setInterval(injectMatrisExportBar, 1000);
})();
</script>
</body>
</html>
"""


def _safe_write_bytes(handler, payload):
    try:
        handler.wfile.write(payload)
        return True
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
        return False




def _load_extra_match_meta(json_path="futbol_oranlari.json"):
    meta_map = {}
    try:
        with open(json_path, "r", encoding="utf-8", errors="replace") as fp:
            rows = json.load(fp)
        if isinstance(rows, list):
            for r in rows:
                if not isinstance(r, dict) or r.get("eid") is None:
                    continue
                eid_s = str(r.get("eid")).strip()
                ulke = str(r.get("Ulke") or r.get("ulke") or "").strip()
                lig = str(r.get("Lig") or r.get("lig") or "").strip()
                mtar = str(r.get("Mac_Tarihi") or r.get("mac_tarihi") or "").strip()
                meta_map[eid_s] = {"ulke": ulke, "lig": lig, "mac_tarihi": mtar}
    except Exception:
        pass
    return meta_map


def build_matris_xlsx_bytes(start_str="", end_str="", only_with_odds=True):
    import io as _io
    import re as _re
    import pandas as _pd
    import openpyxl as _openpyxl
    from openpyxl.styles import Font as _Font, PatternFill as _PatternFill, Alignment as _Alignment, Border as _Border, Side as _Side
    from openpyxl.utils import get_column_letter as _get_col_letter

    start_ts = _pd.to_datetime(start_str) if (start_str and str(start_str).strip()) else _pd.Timestamp.min
    if end_str and str(end_str).strip():
        e_raw = _pd.to_datetime(end_str)
        end_ts = (e_raw + _pd.Timedelta(days=1) - _pd.Timedelta(microseconds=1)) if len(str(end_str).strip()) <= 10 else e_raw
    else:
        end_ts = _pd.Timestamp.max

    conn = sqlite3.connect(DB_PATH)
    try:
        maclar_df = _pd.read_sql_query("SELECT * FROM [guncel_maclar]", conn)
        gecmis_df = _pd.read_sql_query("SELECT * FROM [oran_gecmisi]", conn)
    finally:
        conn.close()

    g_dt = _pd.to_datetime(gecmis_df["ts"], errors="coerce") if "ts" in gecmis_df.columns else _pd.Series([], dtype="datetime64[ns]")
    g_sub = gecmis_df.loc[(g_dt >= start_ts) & (g_dt <= end_ts)].copy() if len(gecmis_df) else gecmis_df.copy()

    def _clean(v):
        if v is None or (isinstance(v, float) and _pd.isna(v)):
            return ""
        s = str(v).strip()
        if not s or s.lower() in ("nan", "none", "null", "nat", "-"):
            return ""
        return s

    def _fmt_dash(v):
        s = _clean(v)
        return s if s else "-"

    def _fmt_date(v):
        dt = _pd.to_datetime(v, errors="coerce")
        if _pd.isna(dt):
            return "-"
        return dt.strftime("%Y-%m-%d %H:%M")

    def _dk_key_and_label(row, fallback_idx):
        dk_raw = _clean(row.get("dk"))
        m = _re.search(r"(\d+)", dk_raw) if dk_raw else None
        if m:
            num = int(m.group(1))
            return num, f"dk{num}"
        return fallback_idx, f"dk{fallback_idx}"

    _extra_meta = _load_extra_match_meta()
    mac_map = {}
    for _, r in maclar_df.iterrows():
        eid = _clean(r.get("eid"))
        if eid:
            em = _extra_meta.get(eid, {})
            raw_lig = _clean(r.get("lig")) or _clean(em.get("lig"))
            raw_ulke = _clean(r.get("ulke")) or _clean(em.get("ulke"))
            if raw_lig and raw_ulke and not raw_lig.startswith(f"[{raw_ulke}]"):
                fmt_lig = f"[{raw_ulke}] {raw_lig}"
            else:
                fmt_lig = raw_lig or raw_ulke or "-"
            raw_tar = _clean(em.get("mac_tarihi")) or _clean(r.get("mac_tarihi")) or _clean(r.get("son_guncelleme"))
            mac_map[eid] = {
                "eid": r.get("eid"),
                "tarih": _fmt_date(raw_tar),
                "lig": fmt_lig,
                "evsahibi": _clean(r.get("ev_sahibi")) or "-",
                "deplasman": _clean(r.get("deplasman")) or "-",
                "ms_skor": _clean(r.get("skor")) or "-",
            }

    per_match_dk = {}
    all_dk_nums = set()

    if len(g_sub) > 0:
        g_sub["_eid_str"] = g_sub["eid"].astype(str).str.strip()
        g_sub["_ts_dt"] = _pd.to_datetime(g_sub["ts"], errors="coerce")
        sort_cols = ["_eid_str", "_ts_dt"] + (["id"] if "id" in g_sub.columns else [])
        g_sub = g_sub.sort_values(sort_cols, kind="mergesort")

        for eid, grp in g_sub.groupby("_eid_str", sort=False):
            dk_cells = {}
            iy_skor = ""
            last_skor = ""
            last_ts = "-"
            seq_idx = 0

            for _, r in grp.iterrows():
                vals = [
                    _fmt_dash(r.get("ms_1")),
                    _fmt_dash(r.get("ms_0")),
                    _fmt_dash(r.get("ms_2")),
                    _fmt_dash(r.get("kg_var")),
                    _fmt_dash(r.get("kg_yok")),
                ]
                skor_s = _clean(r.get("skor"))
                if skor_s:
                    last_skor = skor_s
                ts_s = _fmt_date(r.get("ts"))
                if ts_s != "-":
                    last_ts = ts_s

                if only_with_odds and all(x == "-" for x in vals):
                    continue

                seq_idx += 1
                dk_num, _ = _dk_key_and_label(r, seq_idx)
                if dk_num <= 45 and skor_s:
                    iy_skor = skor_s

                dk_cells[dk_num] = vals
                all_dk_nums.add(dk_num)

            info = mac_map.get(eid, {})
            if not info.get("tarih") or info.get("tarih") == "-":
                mac_map.setdefault(eid, {})["tarih"] = last_ts
            if last_skor:
                mac_map.setdefault(eid, {})["ms_skor"] = last_skor
            mac_map.setdefault(eid, {})["iy_skor"] = iy_skor or "-"
            per_match_dk[eid] = dk_cells

    if "son_guncelleme" in maclar_df.columns and len(maclar_df) > 0:
        m_dt = _pd.to_datetime(maclar_df["son_guncelleme"], errors="coerce")
        m_sub = maclar_df.loc[(m_dt >= start_ts) & (m_dt <= end_ts)]
        for _, r in m_sub.iterrows():
            eid = _clean(r.get("eid"))
            if eid and eid not in per_match_dk:
                per_match_dk[eid] = {}
                _row_iy = _clean(r.get("iy_skor"))
                if not _row_iy or _row_iy == "-":
                    _row_iy = _iy_by_eid.get(eid, "-")
                mac_map.setdefault(eid, {}).setdefault("iy_skor", _row_iy or "-")

    sorted_dk_nums = sorted(all_dk_nums)
    dk_headers = [f"dk{n}" for n in sorted_dk_nums]

    wb = _openpyxl.Workbook()
    ws = wb.active
    ws.title = "Mac Matrisi"

    fixed_headers = ["eid", "tarih", "lig", "evsahibi", "deplasman", "iySkor", "MsSkor"]
    sub_headers = ["1", "0", "2", "KGV", "KGY"]

    # Satir 1: Sabit alanlar ve dk1..dkN grup basliklari
    for idx_f, fh in enumerate(fixed_headers, start=1):
        ws.cell(row=1, column=idx_f, value=fh)

    col_ptr = len(fixed_headers) + 1
    for dh in dk_headers:
        ws.cell(row=1, column=col_ptr, value=dh)
        ws.merge_cells(start_row=1, start_column=col_ptr, end_row=1, end_column=col_ptr + 4)
        col_ptr += 5

    # Satir 2: Sabit baslik altinda alt baslik veya oran 5'lisi
    for idx_f, fh in enumerate(fixed_headers, start=1):
        ws.cell(row=2, column=idx_f, value=fh)

    col_ptr = len(fixed_headers) + 1
    for _ in dk_headers:
        for sh in sub_headers:
            ws.cell(row=2, column=col_ptr, value=sh)
            col_ptr += 1

    # Sabit sutunlari Satir 1-2 arasinda birlestir
    for idx_f in range(1, len(fixed_headers) + 1):
        ws.merge_cells(start_row=1, start_column=idx_f, end_row=2, end_column=idx_f)

    row_ptr = 3
    for eid, dk_cells in per_match_dk.items():
        info = mac_map.get(eid, {})
        ws.cell(row=row_ptr, column=1, value=info.get("eid") or eid)
        ws.cell(row=row_ptr, column=2, value=info.get("tarih") or "-")
        ws.cell(row=row_ptr, column=3, value=info.get("lig") or "-")
        ws.cell(row=row_ptr, column=4, value=info.get("evsahibi") or "-")
        ws.cell(row=row_ptr, column=5, value=info.get("deplasman") or "-")
        ws.cell(row=row_ptr, column=6, value=info.get("iy_skor") or "-")
        ws.cell(row=row_ptr, column=7, value=info.get("ms_skor") or "-")

        c_ptr = len(fixed_headers) + 1
        for dk_num in sorted_dk_nums:
            vals = dk_cells.get(dk_num, ["-", "-", "-", "-", "-"])
            for v in vals:
                ws.cell(row=row_ptr, column=c_ptr, value=v)
                c_ptr += 1
        row_ptr += 1

    thin = _Side(border_style="thin", color="D0D7DE")
    border = _Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr1_fill = _PatternFill("solid", fgColor="1E293B")
    hdr2_fill = _PatternFill("solid", fgColor="334155")
    hdr_font = _Font(color="FFFFFF", bold=True, size=10)
    body_font = _Font(size=10)

    for r_idx in range(1, row_ptr):
        for c_idx in range(1, col_ptr):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = border
            if r_idx in (1, 2):
                cell.fill = hdr1_fill if r_idx == 1 else hdr2_fill
                cell.font = hdr_font
                cell.alignment = _Alignment(horizontal="center", vertical="center")
            else:
                cell.font = body_font
                cell.alignment = _Alignment(horizontal="left" if c_idx in (3, 4, 5) else "center", vertical="center")

    widths = {1: 12, 2: 18, 3: 14, 4: 22, 5: 22, 6: 10, 7: 10}
    for c_idx in range(1, col_ptr):
        ws.column_dimensions[_get_col_letter(c_idx)].width = widths.get(c_idx, 8)

    ws.freeze_panes = "H3"
    buf = _io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/export_matris_xlsx":
            from datetime import datetime as _dt
            qs = parse_qs(parsed.query or "")
            start_q = (qs.get("start", [""])[0] or "").strip()
            end_q = (qs.get("end", [""])[0] or "").strip()
            xlsx_bytes = build_matris_xlsx_bytes(start_q, end_q)
            stamp = _dt.now().strftime("%Y-%m-%d_%H-%M-%S")
            fname = f"Data_{stamp}.xlsx"
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(xlsx_bytes)))
            self.end_headers()
            _safe_write_bytes(self, xlsx_bytes)
            return

        if parsed.path == "/":
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            _safe_write_bytes(self, raw)
            return

        if parsed.path == "/api/state":
            qs = parse_qs(parsed.query)
            eid = qs.get("eid", [None])[0]
            bulletin = load_bulletin_matches()
            live, timeline = load_live_and_timeline(eid=eid)
            with auto_lock:
                auto_snap = dict(auto_state)
            body = json.dumps({
                "bulletin": bulletin,
                "live": live,
                "timeline": timeline,
                "auto": auto_snap,
            }, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            _safe_write_bytes(self, body)
            return

        if parsed.path == "/api/matrix.csv":
            qs = parse_qs(parsed.query)
            eid = qs.get("eid", [None])[0]
            label = qs.get("label", [""])[0]
            show_kg = str(qs.get("show_kg", ["1"])[0]).strip().lower() in ("1", "true", "yes", "on")
            _, timeline = load_live_and_timeline(eid=eid)
            csv_text = build_matrix_csv(eid, label, timeline, show_kg=show_kg)
            raw = ("" + csv_text).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="matris_{eid}.csv"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            _safe_write_bytes(self, raw)
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/sync":
            _, msg = run_sync_once()
            body = json.dumps({"message": msg}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            _safe_write_bytes(self, body)
            return

        if parsed.path == "/api/auto":
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except Exception:
                payload = {}
            with auto_lock:
                if "enabled" in payload:
                    auto_state["enabled"] = bool(payload["enabled"])
                if "dom_score_enabled" in payload:
                    auto_state["dom_score_enabled"] = bool(payload["dom_score_enabled"])
                if "interval_sec" in payload:
                    auto_state["interval_sec"] = max(5, int(payload["interval_sec"]))
                auto_snap = dict(auto_state)
            body = json.dumps({"auto": auto_snap}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            _safe_write_bytes(self, body)
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    t_auto = threading.Thread(target=_auto_sync_loop, daemon=True)
    t_auto.start()

    server = ThreadingHTTPServer(("127.0.0.1", 8080), Handler)
    print("Web paneli çalışıyor: http://127.0.0.1:8080")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSunucu kapatıldı.")
        server.server_close()
