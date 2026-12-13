import json
import os
from collections import Counter

LOG_PATH = "canli_ws_log.jsonl"


def find_score_targets(log_path=LOG_PATH):
    if not os.path.exists(log_path):
        print(f"[UYARI] '{log_path}' bulunamadı.")
        return

    target_counts = Counter()
    score_bearing_targets = Counter()
    sample_hits = {}

    with open(log_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue

            target = rec.get("target") or "UNKNOWN"
            data = rec.get("data") or {}
            target_counts[target] += 1

            hit = False
            if isinstance(data, dict):
                for side in ("ht", "at"):
                    obj = data.get(side)
                    if isinstance(obj, dict) and any(k in obj and obj[k] is not None for k in ("r", "g", "score")):
                        hit = True
                sc = data.get("sc")
                if isinstance(sc, dict) and any(
                    isinstance(sc.get(side), dict) and sc[side].get("r") is not None
                    for side in ("ht", "at")
                ):
                    hit = True
                if any(k in data and data[k] is not None for k in ("score", "r")):
                    hit = True

            if hit:
                score_bearing_targets[target] += 1
                if target not in sample_hits:
                    sample_hits[target] = rec

    print("=== LOG TARGET DAĞILIMI ===")
    for k, v in target_counts.most_common():
        print(f"  {k}: {v} kayıt | skor içeren: {score_bearing_targets.get(k, 0)}")

    print("\n=== SKOR İÇEREN ÖRNEK KAYITLAR ===")
    for t, sample in sample_hits.items():
        print(f"\n[{t}] eid={sample.get('eid')} ts={sample.get('ts')}")
        print(json.dumps(sample.get("data"), ensure_ascii=False)[:600])


if __name__ == "__main__":
    find_score_targets()
