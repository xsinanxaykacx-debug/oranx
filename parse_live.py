import json
import pandas as pd
from datetime import datetime

def load_json_safe(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[UYARI] {path} okunamadı: {e}")
        return None

def parse_events_file(events_path="cap_14.json", config_path="cap_6.json"):
    payload = load_json_safe(events_path)
    if not payload:
        return []

    config = load_json_safe(config_path)

    # Events listesini esnek şekilde bul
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

    print(f"Bulunan toplam event kaydı: {len(events)}")
    if events:
        print("Örnek event anahtarları:", list(events[0].keys()) if isinstance(events[0], dict) else type(events[0]))

    rows = []
    for ev in events:
        if not isinstance(ev, dict):
            continue

        eid = ev.get("i") or ev.get("id") or ev.get("eid")
        sid = ev.get("sid") or ev.get("sportId") or ev.get("st")
        hn = ev.get("hn") or ev.get("homeTeam") or ev.get("home") or ""
        an = ev.get("an") or ev.get("awayTeam") or ev.get("away") or ""
        comp = ev.get("cn") or ev.get("competition") or ev.get("league") or ""

        # Skor / dakika alanları
        sc = ev.get("sc") if isinstance(ev.get("sc"), dict) else {}
        minute = sc.get("min") or ev.get("min") or ev.get("minute") or ""
        ht_score = ""
        at_score = ""
        if isinstance(sc.get("ht"), dict):
            ht_score = sc["ht"].get("r", "")
        if isinstance(sc.get("at"), dict):
            at_score = sc["at"].get("r", "")

        # İlk birkaç market/oran bilgisini düzleştir
        markets = ev.get("m") or ev.get("markets") or []
        ms1 = msx = ms2 = None
        if isinstance(markets, list):
            for m in markets:
                if not isinstance(m, dict):
                    continue
                # Maç sonucu genelde market tipi 1 veya outcomes no 1,2,3
                outcomes = m.get("o") or m.get("outcomes") or []
                if isinstance(outcomes, list) and len(outcomes) == 3:
                    odds_map = {}
                    for o in outcomes:
                        if isinstance(o, dict):
                            odds_map[o.get("no") or o.get("n")] = o.get("o") or o.get("odd")
                    if ms1 is None and (1 in odds_map or 2 in odds_map or 3 in odds_map):
                        ms1 = odds_map.get(1)
                        msx = odds_map.get(2)
                        ms2 = odds_map.get(3)

        rows.append({
            "Zaman": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "eid": eid,
            "sid": sid,
            "Lig": comp,
            "Ev": hn,
            "Deplasman": an,
            "Skor": f"{ht_score}-{at_score}" if (ht_score != "" or at_score != "") else "",
            "Dk": minute,
            "MS_1": ms1,
            "MS_X": msx,
            "MS_2": ms2,
        })

    return rows

if __name__ == "__main__":
    rows = parse_events_file()
    if rows:
        df = pd.DataFrame(rows)
        print("\n--- İLK 25 KAYIT ---")
        print(df.head(25).to_string(index=False))
        df.to_csv("canli_ilk_cikti.csv", index=False, encoding="utf-8-sig")
        print(f"\n[OK] {len(df)} kayıt 'canli_ilk_cikti.csv' dosyasına yazıldı.")
