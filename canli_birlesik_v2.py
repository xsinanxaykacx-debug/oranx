import json
from datetime import datetime
import pandas as pd


def load_base_and_market_map(events_path="fresh_events.json", fallback_json="futbol_oranlari.json"):
    matches_by_eid = {}
    market_lookup = {}  # market_id -> (eid, m_type, m_sub, sov)

    try:
        with open(events_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        events = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else (
            payload.get("data", {}).get("events", []) if isinstance(payload, dict) else []
        )

        for ev in events:
            if not isinstance(ev, dict) or ev.get("sid") != 1:
                continue
            eid = ev.get("i")
            if eid is None:
                continue

            ms_1 = ms_0 = ms_2 = None
            kg_var = kg_yok = None
            alt_ust = {}

            for m in (ev.get("m") or []):
                if not isinstance(m, dict):
                    continue
                mid = m.get("i")
                m_type = m.get("t")
                m_sub = m.get("st")
                sov = m.get("sov")

                if mid is not None:
                    market_lookup[mid] = (eid, m_type, m_sub, sov)

                odd_by_no = {
                    o.get("no"): o.get("odd")
                    for o in (m.get("o") or [])
                    if isinstance(o, dict) and "no" in o
                }

                if m_type == 4 and m_sub == 4 and sov is None:
                    ms_1, ms_0, ms_2 = odd_by_no.get(1), odd_by_no.get(2), odd_by_no.get(3)
                elif m_type == 4 and m_sub == 131:
                    kg_var, kg_yok = odd_by_no.get(1), odd_by_no.get(2)
                elif m_type == 4 and m_sub == 14 and sov is not None:
                    alt_ust[f"Alt_{sov}"] = odd_by_no.get(1)
                    alt_ust[f"Ust_{sov}"] = odd_by_no.get(2)

            row = {
                "eid": eid,
                "s": ev.get("s"),
                "Ev": ev.get("hn", ""),
                "Deplasman": ev.get("an", ""),
                "Skor_Ev": None,
                "Skor_Dep": None,
                "Skor": "",
                "Dk": None,
                "MS_1": ms_1,
                "MS_0": ms_0,
                "MS_2": ms_2,
                "KG_Var": kg_var,
                "KG_Yok": kg_yok,
                "WS_Guncelleme": 0,
                "Son_WS_Zaman": "",
            }
            row.update(alt_ust)
            matches_by_eid[eid] = row

    except FileNotFoundError:
        with open(fallback_json, "r", encoding="utf-8") as f:
            for r in json.load(f):
                if r.get("eid") is not None:
                    matches_by_eid[r["eid"]] = dict(r)

    return matches_by_eid, market_lookup


def apply_ws_stream(matches_by_eid, market_lookup, log_path="canli_ws_log.jsonl"):
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        print(f"[BİLGİ] '{log_path}' bulunamadı.")
        return matches_by_eid

    processed = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue

        eid = rec.get("eid")
        target = rec.get("target")
        data = rec.get("data") or {}
        if eid not in matches_by_eid:
            continue

        row = matches_by_eid[eid]
        row["WS_Guncelleme"] = row.get("WS_Guncelleme", 0) + 1
        row["Son_WS_Zaman"] = rec.get("ts", "")
        processed += 1

        if target == "currentScore":
            if "min" in data:
                row["Dk"] = data["min"]
            ht = data.get("ht") or {}
            at = data.get("at") or {}
            if isinstance(ht, dict) and "r" in ht:
                row["Skor_Ev"] = ht["r"]
            if isinstance(at, dict) and "r" in at:
                row["Skor_Dep"] = at["r"]
            if row["Skor_Ev"] is not None or row["Skor_Dep"] is not None:
                row["Skor"] = f"{row['Skor_Ev'] if row['Skor_Ev'] is not None else 0}-{row['Skor_Dep'] if row['Skor_Dep'] is not None else 0}"

        elif target in ("currentOdds", "currentEvents"):
            if "mc" in data and row.get("Dk") is None:
                row["Dk"] = data["mc"]

            for m in (data.get("m") or []):
                if not isinstance(m, dict):
                    continue
                mid = m.get("i")
                info = market_lookup.get(mid)
                if not info:
                    continue
                _, m_type, m_sub, sov = info

                for o in (m.get("o") or []):
                    if not isinstance(o, dict):
                        continue
                    no = o.get("n") if "n" in o else o.get("no")
                    odd_val = o.get("o") if "o" in o else o.get("odd")
                    if odd_val is None:
                        continue

                    if m_type == 4 and m_sub == 4 and sov is None:
                        if no == 1:
                            row["MS_1"] = odd_val
                        elif no == 2:
                            row["MS_0"] = odd_val
                        elif no == 3:
                            row["MS_2"] = odd_val
                    elif m_type == 4 and m_sub == 131:
                        if no == 1:
                            row["KG_Var"] = odd_val
                        elif no == 2:
                            row["KG_Yok"] = odd_val
                    elif m_type == 4 and m_sub == 14 and sov is not None:
                        if no == 1:
                            row[f"Alt_{sov}"] = odd_val
                        elif no == 2:
                            row[f"Ust_{sov}"] = odd_val

    print(f"[OK] {processed} adet eşleşen WS olayı oran/skor tablosuna uygulandı.")
    return matches_by_eid


if __name__ == "__main__":
    matches, m_map = load_base_and_market_map()
    updated = apply_ws_stream(matches, m_map)
    df = pd.DataFrame(list(updated.values()))
    if not df.empty:
        canli = df[df["s"] == 1].copy()
        out_csv = f"canli_guncel_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        canli.to_csv(out_csv, index=False, encoding="utf-8-sig")
        cols = [c for c in ["eid", "Dk", "Skor", "Ev", "Deplasman", "MS_1", "MS_0", "MS_2", "KG_Var", "KG_Yok", "WS_Guncelleme"] if c in canli.columns]
        print(canli[cols].to_string(index=False))
        print(f"\n[OK] '{out_csv}' kaydedildi.")
