import json
from datetime import datetime
import pandas as pd


def load_base_matches(path="futbol_oranlari.json"):
    try:
        with open(path, "r", encoding="utf-8") as f:
            records = json.load(f)
        return {r["eid"]: dict(r) for r in records if r.get("eid") is not None}
    except Exception as exc:
        print(f"[HATA] {path} okunamadı: {exc}")
        return {}


def apply_ws_logs(matches_by_eid, log_path="canli_ws_log.jsonl"):
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        print(f"[BİLGİ] '{log_path}' henüz yok; yalnızca başlangıç snapshot tablosu üretiliyor.")
        return matches_by_eid

    guncellenen = 0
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
        row["Son_WS_Zaman"] = rec.get("ts")

        if target == "currentScore":
            if "min" in data:
                row["Dk"] = data["min"]
            if "sec" in data:
                row["Sn"] = data["sec"]
            ht = data.get("ht") or {}
            at = data.get("at") or {}
            if "r" in ht or "r" in at:
                row["Skor"] = f"{ht.get('r', row.get('Skor_Ev', 0))}-{at.get('r', row.get('Skor_Dep', 0))}"
            guncellenen += 1

        elif target in ("currentOdds", "currentEvents"):
            if "mc" in data:
                row["Dk"] = data["mc"]
            # Market güncellemelerini özet metin veya son oran olarak işaretle
            markets = data.get("m") or []
            if isinstance(markets, list) and markets:
                row["Son_Market_Guncelleme"] = len(markets)
            guncellenen += 1

    print(f"[OK] {len(lines)} WS satırı işlendi ({guncellenen} olay eşleşti).")
    return matches_by_eid


if __name__ == "__main__":
    base = load_base_matches()
    merged = apply_ws_logs(base)
    df = pd.DataFrame(list(merged.values()))
    if not df.empty:
        canli = df[df["s"] == 1] if "s" in df.columns else df
        out_name = f"canli_birlesik_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        canli.to_csv(out_name, index=False, encoding="utf-8-sig")
        cols = [c for c in ["eid", "Dk", "Skor", "Ev", "Deplasman", "MS_1", "MS_0", "MS_2", "Son_WS_Zaman"] if c in canli.columns]
        print(canli[cols].to_string(index=False))
        print(f"\n[OK] '{out_name}' kaydedildi.")
