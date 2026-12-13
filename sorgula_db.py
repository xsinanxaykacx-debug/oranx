import sqlite3
import sys
import pandas as pd

DB_PATH = "canli_iddaa.db"


def guncel_ozet():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("""
        SELECT
            g.eid,
            g.dk,
            g.skor,
            g.ev,
            g.deplasman,
            g.ms_1,
            g.ms_0,
            g.ms_2,
            g.kg_var,
            g.kg_yok,
            COUNT(h.id) AS gecmis_kayit
        FROM guncel_maclar g
        LEFT JOIN oran_gecmisi h ON g.eid = h.eid
        GROUP BY g.eid
        ORDER BY gecmis_kayit DESC, g.eid
    """, conn)
    conn.close()
    print(df.to_string(index=False))


def mac_gecmisi(eid):
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("""
        SELECT id, ts, kaynak, dk, skor, ms_1, ms_0, ms_2, kg_var, kg_yok
        FROM oran_gecmisi
        WHERE eid = ?
        ORDER BY id ASC
    """, conn, params=(int(eid),))
    conn.close()
    print(f"\n--- eid={eid} Oran ve Dakika Geçmişi ({len(df)} kayıt) ---")
    print(df.to_string(index=False))


if __name__ == "__main__":
    guncel_ozet()
    if len(sys.argv) > 1:
        mac_gecmisi(sys.argv[1])
