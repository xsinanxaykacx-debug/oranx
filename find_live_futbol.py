import json
from collections import Counter

with open("cap_14.json", "r", encoding="utf-8") as f:
    ev_data = json.load(f)

events = ev_data.get("events") if isinstance(ev_data, dict) and isinstance(ev_data.get("events"), list) else (
    ev_data.get("data", {}).get("events", []) if isinstance(ev_data, dict) else ev_data
)

futbol = [ev for ev in events if isinstance(ev, dict) and ev.get("sid") == 1]
print("Futbol status (s) dağılımı:", dict(Counter(ev.get("s") for ev in futbol)))

dolu_futbol = [ev for ev in futbol if isinstance(ev.get("m"), list) and len(ev.get("m")) > 0]
print("Market listesi dolu futbol maçı sayısı:", len(dolu_futbol))

for idx, ev in enumerate(dolu_futbol[:3], 1):
    print(f"\n--- Dolu Futbol #{idx}: {ev.get('hn')} vs {ev.get('an')} (i={ev.get('i')}, s={ev.get('s')}) ---")
    for m in ev.get("m", [])[:6]:
        print("  Market:", {k: v for k, v in m.items() if k != "o"}, "-> o:", m.get("o"))

# cap_6.json market config yapısı
try:
    with open("cap_6.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)
    cfg_data = cfg.get("data")
    print("\ncap_6.json data tipi:", type(cfg_data).__name__)
    if isinstance(cfg_data, dict):
        print("cap_6 data anahtarları:", list(cfg_data.keys())[:15])
    elif isinstance(cfg_data, list) and cfg_data:
        print("cap_6 data[0] anahtarları:", list(cfg_data[0].keys()) if isinstance(cfg_data[0], dict) else type(cfg_data[0]))
        print("cap_6 data[0] örneği:", cfg_data[0])
except Exception as e:
    print("cap_6 hata:", e)
