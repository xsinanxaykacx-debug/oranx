import json
from collections import Counter

with open("cap_14.json", "r", encoding="utf-8") as f:
    ev_data = json.load(f)

events = ev_data.get("events") if isinstance(ev_data, dict) and isinstance(ev_data.get("events"), list) else (
    ev_data.get("data", {}).get("events", []) if isinstance(ev_data, dict) else ev_data
)

sid_counts = Counter(ev.get("sid") for ev in events if isinstance(ev, dict))
print("Spor ID (sid) dağılımı:", dict(sid_counts))

# sid=1 (Futbol) için ilk 3 kaydın market yapısını incele
futbol_samples = [ev for ev in events if isinstance(ev, dict) and ev.get("sid") == 1][:3]
for idx, ev in enumerate(futbol_samples, 1):
    print(f"\n--- Futbol Örnek #{idx}: {ev.get('hn')} vs {ev.get('an')} (i={ev.get('i')}, s={ev.get('s')}) ---")
    markets = ev.get("m", [])
    print(f"Toplam market sayısı: {len(markets)}")
    for m in markets[:5]:
        print("  Market:", {k: v for k, v in m.items() if k != "o"}, "-> outcomes:", m.get("o"))

# cap_6.json üst anahtarları
try:
    with open("cap_6.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)
    print("\ncap_6.json tipi/anahtarları:", list(cfg.keys()) if isinstance(cfg, dict) else type(cfg).__name__)
except Exception as e:
    print("\ncap_6.json okunamadı:", e)
