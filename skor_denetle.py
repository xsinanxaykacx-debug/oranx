import json
import os
import pandas as pd

LOG_PATH = "canli_ws_log.jsonl"


def has_score_fields(d):
    if not isinstance(d, dict):
        return False
    for side in ("ht", "at"):
        obj = d.get(side)
        if isinstance(obj, dict):
            for k in ("r", "g", "score"):
                if k in obj and obj[k] is not None:
                    return True
    sc = d.get("sc")
    if isinstance(sc, dict):
        for side in ("ht", "at"):
            obj = sc.get(side)
            if isinstance(obj, dict) and obj.get("r") is not None:
                return True
    return False


def analyze_current_score(log_path=LOG_PATH):
    if not os.path.exists(log_path):
        print(f"[UYARI] '{log_path}' bulunamadı.")
        return

    stats = {}
    total_score_msgs = 0

    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue

            if rec.get("target") != "currentScore":
                continue

            total_score_msgs += 1
            eid = rec.get("eid") or (rec.get("data") or {}).get("id")
            data = rec.get("data") or {}
            ht = data.get("ht") if isinstance(data.get("ht"), dict) else {}
            at = data.get("at") if isinstance(data.get("at"), dict) else {}

            st = stats.setdefault(eid, {
                "eid": eid,
                "score_frame": 0,
                "ht_at_skor_geldi": 0,
                "sadece_min_stat": 0,
                "son_dk": None,
                "son_skor": "-",
                "gorulen_alanlar": set(),
            })

            st["score_frame"] += 1
            for k, v in data.items():
                if k not in ("sid", "id", "t"):
                    st["gorulen_alanlar"].add(k)
            for k in ht.keys():
                st["gorulen_alanlar"].add(f"ht.{k}")
            for k in at.keys():
                st["gorulen_alanlar"].add(f"at.{k}")

            if "min" in data and data["min"] is not None:
                st["son_dk"] = data["min"]

            if has_score_fields(data):
                st["ht_at_skor_geldi"] += 1
                ev_r = ht.get("r") if "r" in ht and ht.get("r") is not None else 0
                dep_r = at.get("r") if "r" in at and at.get("r") is not None else 0
                st["son_skor"] = f"{ev_r}-{dep_r}"
            else:
                st["sadece_min_stat"] += 1

    rows = []
    for _, v in stats.items():
        rows.append({
            "eid": v["eid"],
            "score_frame": v["score_frame"],
            "skor_frame": v["ht_at_skor_geldi"],
            "stat_min_frame": v["sadece_min_stat"],
            "son_dk": v["son_dk"],
            "son_skor": v["son_skor"],
            "alanlar": ", ".join(sorted(v["gorulen_alanlar"])),
        })

    df = pd.DataFrame(rows)
    if df.empty:
        print("[BİLGİ] Log dosyasında 'currentScore' satırı bulunamadı.")
        return

    df = df.sort_values(by=["skor_frame", "score_frame"], ascending=[False, False])
    print(f"Toplam currentScore mesajı: {total_score_msgs} | Farklı eid sayısı: {len(df)}")
    print(f"Gerçek skor (ht/at) gelen maç sayısı: {(df['skor_frame'] > 0).sum()} | Hiç skor gelmeyen maç: {(df['skor_frame'] == 0).sum()}\n")
    print(df.to_string(index=False))
    df.to_csv("current_score_rapor.csv", index=False, encoding="utf-8-sig")
    print("\n[OK] 'current_score_rapor.csv' kaydedildi.")


if __name__ == "__main__":
    analyze_current_score()
