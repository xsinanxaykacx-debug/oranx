import os
import shutil
import sqlite3
from datetime import datetime

DB_PATH = "canli_iddaa.db"
UNIQUE_STATE_ONLY = True  # True: ayni durum (dk, skor, 5 oran) tabloda bir kez kalir


def _num(v):
    if v is None or v == "":
        return None
    try:
        return round(float(v), 4)
    except Exception:
        return None


def _state_key(row):
    # row: (id, ts, kaynak, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok)
    dk_val = int(row[4]) if row[4] is not None else None
    return (
        dk_val,
        (row[5] or "").strip(),
        _num(row[6]),
        _num(row[7]),
        _num(row[8]),
        _num(row[9]),
        _num(row[10]),
    )


def run_clean(db_path=DB_PATH, unique_only=UNIQUE_STATE_ONLY):
    if not os.path.exists(db_path):
        print(f"[HATA] '{db_path}' bulunamadi.")
        return

    bak_name = f"{db_path}.{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak"
    shutil.copy2(db_path, bak_name)

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    before_cnt = cur.execute("SELECT COUNT(*) FROM oran_gecmisi").fetchone()[0]
    eids = [r[0] for r in cur.execute("SELECT DISTINCT eid FROM oran_gecmisi ORDER BY eid").fetchall()]

    keep_ids = []
    adim_map = {}

    for eid in eids:
        rows = cur.execute("""
            SELECT id, ts, kaynak, eid, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
            FROM oran_gecmisi
            WHERE eid = ?
            ORDER BY id ASC
        """, (eid,)).fetchall()

        if not rows:
            continue

        if unique_only:
            seen = set()
            kept = []
            for r in rows:
                k = _state_key(r)
                if k not in seen:
                    seen.add(k)
                    kept.append(r)
            if rows[-1][0] not in {x[0] for x in kept}:
                kept.append(rows[-1])
        else:
            kept = [rows[0]]
            for r in rows[1:]:
                if _state_key(r) != _state_key(kept[-1]):
                    kept.append(r)

        keep_ids.extend(r[0] for r in kept)
        adim_map[eid] = len(kept)

    keep_set = set(keep_ids)
    all_ids = [r[0] for r in cur.execute("SELECT id FROM oran_gecmisi").fetchall()]
    del_ids = [row_id for row_id in all_ids if row_id not in keep_set]

    for i in range(0, len(del_ids), 900):
        part = del_ids[i : i + 900]
        ph = ",".join("?" for _ in part)
        cur.execute(f"DELETE FROM oran_gecmisi WHERE id IN ({ph})", part)

    for eid, cnt in adim_map.items():
        cur.execute("UPDATE guncel_maclar SET adim = ? WHERE eid = ?", (cnt, eid))

    conn.commit()
    after_cnt = cur.execute("SELECT COUNT(*) FROM oran_gecmisi").fetchone()[0]
    cur.execute("VACUUM")
    conn.close()

    print(
        f"[OK] Yedek: {bak_name} | oran_gecmisi: {before_cnt} -> {after_cnt} "
        f"(Silinen: {len(del_ids)}) | eid=3464810 yeni adim: {adim_map.get(3464810, 0)}"
    )


if __name__ == "__main__":
    run_clean()
