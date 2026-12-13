import json
import os
from datetime import datetime
import pandas as pd
import requests

LIVE_URL = "https://sportsbookv2.iddaa.com/sportsbook/events?st=0&type=1&version=0"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.iddaa.com",
    "Referer": "https://www.iddaa.com/",
}


def _event_list(payload):
    if isinstance(payload, dict):
        if isinstance(payload.get("events"), list):
            return payload["events"]
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            return data["events"]
        if isinstance(data, list):
            return data
    return payload if isinstance(payload, list) else []


def _start_delta_minutes(ev, now=None):
    """Başlama zamanı - şu an; negatif değer maçın başlamış olduğunu gösterir."""
    raw = ev.get("d")
    if raw in (None, ""):
        return None
    try:
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        start = datetime.fromtimestamp(ts)
        current = now or datetime.now()
        return (start - current).total_seconds() / 60.0
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _merge_bulletin_events(fresh_payload, cache_path="cap_14.json"):
    """
    Ana API listesini korur. cap_14 içinden yalnızca başlama zamanı
    şu andan 7-87 dakika önce olan futbol maçlarını tamamlayıcı olarak ekler.
    Canlı maçın kesin ayrımı ws_canli_kaydet.py tarafından canlı sayfa DOM'uyla yapılır.
    """
    fresh_events = _event_list(fresh_payload)
    merged = {}
    for ev in fresh_events:
        if not isinstance(ev, dict) or ev.get("sid") != 1:
            continue
        eid = ev.get("i") or ev.get("eid")
        if eid is not None:
            merged[str(eid)] = ev

    added = 0
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8-sig") as fp:
                cached_payload = json.load(fp)
            now = datetime.now()
            for ev in _event_list(cached_payload):
                if not isinstance(ev, dict) or ev.get("sid") != 1:
                    continue
                eid = ev.get("i") or ev.get("eid")
                if eid is None or str(eid) in merged:
                    continue
                delta = _start_delta_minutes(ev, now)
                if delta is not None and -87.0 <= delta <= -7.0:
                    merged[str(eid)] = ev
                    added += 1
        except Exception as exc:
            print(f"[BİLGİ] cap_14 tamamlayıcı verisi okunamadı: {exc}")

    events = list(merged.values())
    print(f"[BÜLTEN] Ana API futbol: {sum(1 for e in fresh_events if isinstance(e, dict) and e.get('sid') == 1)}"
          f" | -7/-87 dk tamamlayıcı: {added} | Birleşik futbol: {len(events)}")
    return {"events": events}


def load_events_payload(fallback_file="cap_14.json"):
    try:
        resp = requests.get(LIVE_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        with open("fresh_events.json", "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        merged = _merge_bulletin_events(payload, fallback_file)
        with open("bulten_events.json", "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        print("[OK] iddaa ana API verisi alındı; bülten birleşik liste hazır.")
        return merged
    except Exception as exc:
        print(f"[BİLGİ] Canlı istek alınamadı ({exc}); '{fallback_file}' kullanılıyor.")
        if os.path.exists("bulten_events.json"):
            with open("bulten_events.json", "r", encoding="utf-8-sig") as f:
                return json.load(f)
        with open(fallback_file, "r", encoding="utf-8-sig") as f:
            payload = json.load(f)
        cached = [
            ev for ev in _event_list(payload)
            if isinstance(ev, dict) and ev.get("sid") == 1
            and (_start_delta_minutes(ev) is not None)
            and -87.0 <= _start_delta_minutes(ev) <= 1440.0
        ]
        return {"events": cached}



def load_comp_lookup(path="cap_3.json"):
    lookup = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fp:
            raw = json.load(fp)
        data = raw.get("data") if isinstance(raw, dict) else raw
        items = []
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, dict):
                    items.append((str(k), v))
                elif isinstance(v, list):
                    for sub in v:
                        if isinstance(sub, dict):
                            cid_k = sub.get("i") or sub.get("id") or sub.get("ci") or sub.get("competitionId")
                            if cid_k is not None:
                                items.append((str(cid_k), sub))
        elif isinstance(data, list):
            for sub in data:
                if isinstance(sub, dict):
                    cid_k = sub.get("i") or sub.get("id") or sub.get("ci") or sub.get("competitionId")
                    if cid_k is not None:
                        items.append((str(cid_k), sub))
        for k, meta in items:
            ulke = str(meta.get("cid") or meta.get("countryId") or "").strip()
            lig = str(meta.get("n") or meta.get("sn") or meta.get("competitionName") or "").strip()
            lookup[k] = (ulke, lig)
    except Exception:
        pass
    return lookup


def fmt_match_ts(d_val):
    if d_val is None or d_val == "":
        return ""
    try:
        ts = float(d_val)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(d_val)


def extract_events(payload):
    if isinstance(payload, dict):
        if isinstance(payload.get("events"), list):
            return payload["events"]
        if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("events"), list):
            return payload["data"]["events"]
        if isinstance(payload.get("data"), list):
            return payload["data"]
    return payload if isinstance(payload, list) else []


def parse_futbol_odds(payload):
    events = extract_events(payload)
    comp_lookup = load_comp_lookup()
    rows = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for ev in events:
        if not isinstance(ev, dict) or ev.get("sid") != 1:
            continue

        eid = ev.get("i")
        hn = ev.get("hn", "")
        an = ev.get("an", "")
        status = ev.get("s")
        markets = ev.get("m") or []

        ms_1 = ms_0 = ms_2 = None
        kg_var = kg_yok = None
        alt_ust = {}

        for m in markets:
            if not isinstance(m, dict):
                continue
            m_type = m.get("t")
            m_sub = m.get("st")
            sov = m.get("sov")
            outcomes = m.get("o") or []

            odd_by_no = {}
            for o in outcomes:
                if isinstance(o, dict) and "no" in o:
                    odd_by_no[o["no"]] = o.get("odd")

            # MS 1-0-2 (t=4, st=4, sov yok)
            if m_type == 4 and m_sub == 4 and sov is None:
                ms_1 = odd_by_no.get(1)
                ms_0 = odd_by_no.get(2)
                ms_2 = odd_by_no.get(3)

            # KG Var / Yok (t=4, st=131)
            elif m_type == 4 and m_sub == 131:
                kg_var = odd_by_no.get(1)
                kg_yok = odd_by_no.get(2)

            # Alt / Üst baremleri (t=4, st=14, sov dolu)
            elif m_type == 4 and m_sub == 14 and sov is not None:
                alt_ust[f"Alt_{sov}"] = odd_by_no.get(1)
                alt_ust[f"Ust_{sov}"] = odd_by_no.get(2)

        ci_val = ev.get("ci")
        ulke_val, lig_val = comp_lookup.get(str(ci_val), ("", "")) if ci_val is not None else ("", "")
        mac_tarihi_val = fmt_match_ts(ev.get("d"))
        row = {
            "Zaman": now_str,
            "eid": eid,
            "Mac_Tarihi": mac_tarihi_val,
            "Ulke": ulke_val,
            "Lig": lig_val,
            "s": status,
            "Ev": hn,
            "Deplasman": an,
            "MS_1": ms_1,
            "MS_0": ms_0,
            "MS_2": ms_2,
            "KG_Var": kg_var,
            "KG_Yok": kg_yok,
            "Market_Sayisi": len(markets),
        }
        row.update(alt_ust)
        rows.append(row)

    return rows


if __name__ == "__main__":
    payload = load_events_payload()
    rows = parse_futbol_odds(payload)
    df = pd.DataFrame(rows)

    print(f"Toplam futbol (sid=1) maç sayısı: {len(df)}")
    if not df.empty:
        canli_df = df[df["s"] == 1]
        print(f"API s=1 durumlu maç (bilgi amaçlı): {len(canli_df)}")
        print("\n--- API s=1 MAÇLARI (kesin canlı ayrımı ws_canli_kaydet.py DOM taramasıyla yapılır) ---")
        cols = [c for c in ["eid", "Ev", "Deplasman", "MS_1", "MS_0", "MS_2", "KG_Var", "KG_Yok", "Alt_1.5", "Ust_1.5"] if c in df.columns]
        print(canli_df[cols].to_string(index=False))

        df.to_csv("futbol_oranlari.csv", index=False, encoding="utf-8-sig")
        df.to_json("futbol_oranlari.json", orient="records", force_ascii=False, indent=2)
        print("\n[OK] 'futbol_oranlari.csv' ve 'futbol_oranlari.json' kaydedildi.")
