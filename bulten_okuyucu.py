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

import json
import os
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EVENTS_PATH = os.path.join(BASE_DIR, "fresh_events.json")
FALLBACK_EVENTS = os.path.join(BASE_DIR, "cap_14.json")
FALLBACK_JSON = os.path.join(BASE_DIR, "futbol_oranlari.json")
FALLBACK_CSV = os.path.join(BASE_DIR, "futbol_oranlari.csv")


def _is_football_event(ev):
    if not isinstance(ev, dict):
        return False
    try:
        return int(ev.get("sid")) == 1
    except (TypeError, ValueError):
        return False


def load_bulletin_matches():
    # Öncelik: futbol_oran_cek.py tarafından birleştirilmiş ve tekilleştirilmiş bülten.
    if os.path.exists(FALLBACK_JSON):
        try:
            with open(FALLBACK_JSON, "r", encoding="utf-8-sig") as fp:
                recs = json.load(fp)
            if isinstance(recs, list) and recs:
                return [
                    {
                        "eid": r.get("eid"),
                        "s": r.get("s"),
                        "ev": r.get("Ev", ""),
                        "deplasman": r.get("Deplasman", ""),
                        "tarih": _exor_ev_meta(None, r)[0],
                        "ulke": _exor_ev_meta(None, r)[1],
                        "lig": _exor_ev_meta(None, r)[2],
                        "ms_1": r.get("MS_1"),
                        "ms_0": r.get("MS_0"),
                        "ms_2": r.get("MS_2"),
                        "kg_var": r.get("KG_Var"),
                        "kg_yok": r.get("KG_Yok"),
                        "market_sayisi": r.get("Market_Sayisi", 0),
                    }
                    for r in recs if isinstance(r, dict)
                ]
        except Exception:
            pass
    for path in (EVENTS_PATH, FALLBACK_EVENTS):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            continue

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
            if not isinstance(ev, dict):
                continue
            if not _is_football_event(ev):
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
                "eid": ev.get("i") if ev.get("i") is not None else ev.get("eid"),
                "s": ev.get("s"),
                "ev": ev.get("hn") or ev.get("Ev") or "",
                "deplasman": ev.get("an") or ev.get("Deplasman") or "",
                "tarih": _exor_ev_meta(ev)[0],
                "ulke": _exor_ev_meta(ev)[1],
                "lig": _exor_ev_meta(ev)[2],
                "ms_1": ms_1 if ms_1 is not None else ev.get("MS_1"),
                "ms_0": ms_0 if ms_0 is not None else ev.get("MS_0"),
                "ms_2": ms_2 if ms_2 is not None else ev.get("MS_2"),
                "kg_var": kg_var if kg_var is not None else ev.get("KG_Var"),
                "kg_yok": kg_yok if kg_yok is not None else ev.get("KG_Yok"),
                "market_sayisi": len(ev.get("m") or []) if isinstance(ev.get("m"), list) else (ev.get("Market_Sayisi") or 0),
            })
        if out:
            return out

    if os.path.exists(FALLBACK_JSON):
        try:
            with open(FALLBACK_JSON, "r", encoding="utf-8") as f:
                recs = json.load(f)
            if isinstance(recs, list) and recs:
                return [
                    {
                        "eid": r.get("eid"),
                        "s": r.get("s"),
                        "ev": r.get("Ev", ""),
                        "deplasman": r.get("Deplasman", ""),
                        "tarih": _exor_ev_meta(None, r)[0],
                        "ulke": _exor_ev_meta(None, r)[1],
                        "lig": _exor_ev_meta(None, r)[2],
                        "ms_1": r.get("MS_1"),
                        "ms_0": r.get("MS_0"),
                        "ms_2": r.get("MS_2"),
                        "kg_var": r.get("KG_Var"),
                        "kg_yok": r.get("KG_Yok"),
                        "market_sayisi": r.get("Market_Sayisi", 0),
                    }
                    for r in recs
                ]
        except Exception:
            pass

    if os.path.exists(FALLBACK_CSV):
        try:
            df = pd.read_csv(FALLBACK_CSV)
            return [
                {
                    "eid": r.get("eid"),
                    "s": r.get("s"),
                    "ev": r.get("Ev", ""),
                    "deplasman": r.get("Deplasman", ""),
                        "tarih": _exor_ev_meta(None, r)[0],
                        "ulke": _exor_ev_meta(None, r)[1],
                        "lig": _exor_ev_meta(None, r)[2],
                    "ms_1": None if pd.isna(r.get("MS_1")) else r.get("MS_1"),
                    "ms_0": None if pd.isna(r.get("MS_0")) else r.get("MS_0"),
                    "ms_2": None if pd.isna(r.get("MS_2")) else r.get("MS_2"),
                    "kg_var": None if pd.isna(r.get("KG_Var")) else r.get("KG_Var"),
                    "kg_yok": None if pd.isna(r.get("KG_Yok")) else r.get("KG_Yok"),
                    "market_sayisi": 0 if pd.isna(r.get("Market_Sayisi")) else int(r.get("Market_Sayisi")),
                }
                for _, r in df.iterrows()
            ]
        except Exception:
            pass

    return []
