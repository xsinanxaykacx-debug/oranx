import sqlite3
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

DB_PATH = "canli_iddaa.db"
OUT_XLSX = "matris_tek_satir.xlsx"

# Tarih veya tarih+saat araligi:
# Ornek: "2026-12-13 00:00:00" .. "2026-12-13 23:59:59"
START_DT = "2026-12-13 00:00:00"
END_DT   = "2026-12-13 23:59:59"

start_ts = pd.to_datetime(START_DT)
end_raw = pd.to_datetime(END_DT)
end_ts = (end_raw + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)) if len(END_DT.strip()) <= 10 else end_raw

conn = sqlite3.connect(DB_PATH)
maclar_df = pd.read_sql_query("SELECT * FROM [guncel_maclar]", conn)
gecmis_df = pd.read_sql_query("SELECT * FROM [oran_gecmisi]", conn)
conn.close()

# Tarih araligina gore oran_gecmisi filtrele
g_dt = pd.to_datetime(gecmis_df["ts"], errors="coerce")
g_sub = gecmis_df.loc[(g_dt >= start_ts) & (g_dt <= end_ts)].copy()

# guncel_maclar bilgisini eid ile eslestir
mac_map = {}
for _, r in maclar_df.iterrows():
    eid = str(r.get("eid", "")).strip()
    if eid:
        ev = str(r.get("ev_sahibi") or "").strip()
        dep = str(r.get("deplasman") or "").strip()
        mac_ad = f"{ev} vs {dep}".strip(" vs")
        mac_map[eid] = {
            "eid": r.get("eid"),
            "mac": mac_ad or eid,
            "adim": r.get("adim"),
            "son_skor": r.get("skor") or "",
        }

# Her eid icin zaman sirali adim/dakika gruplari olustur
g_sub["_eid_str"] = g_sub["eid"].astype(str).str.strip()
g_sub["_ts_dt"] = pd.to_datetime(g_sub["ts"], errors="coerce")
g_sub = g_sub.sort_values(["_eid_str", "_ts_dt", "id"], kind="mergesort")

def fmt_val(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "-"
    s = str(v).strip()
    return s if s != "" else "-"

def make_slot_label(idx, row):
    dk_raw = row.get("dk")
    skor_raw = str(row.get("skor") or "").strip() or "0-0"
    if dk_raw is not None and not (isinstance(dk_raw, float) and pd.isna(dk_raw)) and str(dk_raw).strip() != "":
        dk_str = str(dk_raw).strip()
        if not dk_str.lower().startswith("dk"):
            dk_str = f"Dk{dk_str}"
        return f"{dk_str} [{skor_raw}]"
    return f"Adım{idx}"

ordered_slots = []
seen_slots = set()
per_match_cells = {}

for eid, grp in g_sub.groupby("_eid_str", sort=False):
    cells = {}
    step_num = 0
    for _, r in grp.iterrows():
        step_num += 1
        label = make_slot_label(step_num, r)
        if label not in seen_slots:
            seen_slots.add(label)
            ordered_slots.append(label)
        cells[label] = [
            fmt_val(r.get("ms_1")),
            fmt_val(r.get("ms_0")),
            fmt_val(r.get("ms_2")),
            fmt_val(r.get("kg_var")),
            fmt_val(r.get("kg_yok")),
        ]
    per_match_cells[eid] = (cells, step_num)

# Tarih araliginda gecmis satiri olmayan ama guncel_maclar'da bulunan maclari da ekle
m_dt = pd.to_datetime(maclar_df["son_guncelleme"], errors="coerce")
m_sub = maclar_df.loc[(m_dt >= start_ts) & (m_dt <= end_ts)]
for _, r in m_sub.iterrows():
    eid = str(r.get("eid", "")).strip()
    if eid and eid not in per_match_cells:
        per_match_cells[eid] = ({}, r.get("adim") or 0)

# Excel olustur (2 satirli ust baslik + her mac tek satir)
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Tek Satir Matris"

fixed_headers = ["eid", "Maç", "Adım", "Son Skor"]
sub_headers = ["1", "0", "2", "KGV", "KGY"]

# Satir 1: Grup basliklari
ws.cell(row=1, column=1, value="Sabit Maç Bilgisi")
ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)

col_ptr = 5
for slot in ordered_slots:
    ws.cell(row=1, column=col_ptr, value=slot)
    ws.merge_cells(start_row=1, start_column=col_ptr, end_row=1, end_column=col_ptr + 4)
    col_ptr += 5

# Satir 2: Alt sutun basliklari
for i, fh in enumerate(fixed_headers, start=1):
    ws.cell(row=2, column=i, value=fh)

col_ptr = 5
for _ in ordered_slots:
    for sh in sub_headers:
        ws.cell(row=2, column=col_ptr, value=sh)
        col_ptr += 1

# Satir 3+: Her mac tek satir
row_ptr = 3
for eid, (cells, last_step) in per_match_cells.items():
    info = mac_map.get(eid, {
        "eid": eid,
        "mac": eid,
        "adim": last_step,
        "son_skor": "",
    })
    adim_val = info["adim"] if (info["adim"] is not None and not (isinstance(info["adim"], float) and pd.isna(info["adim"]))) else last_step
    ws.cell(row=row_ptr, column=1, value=info["eid"])
    ws.cell(row=row_ptr, column=2, value=info["mac"])
    ws.cell(row=row_ptr, column=3, value=adim_val)
    ws.cell(row=row_ptr, column=4, value=info["son_skor"])

    c_ptr = 5
    for slot in ordered_slots:
        vals = cells.get(slot, ["-", "-", "-", "-", "-"])
        for v in vals:
            ws.cell(row=row_ptr, column=c_ptr, value=v)
            c_ptr += 1
    row_ptr += 1

# Temel bicimlendirme
thin = Side(border_style="thin", color="D0D7DE")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
hdr1_fill = PatternFill("solid", fgColor="1E293B")
hdr2_fill = PatternFill("solid", fgColor="334155")
hdr_font = Font(color="FFFFFF", bold=True, size=10)
body_font = Font(size=10)

for r_idx in range(1, row_ptr):
    for c_idx in range(1, col_ptr):
        cell = ws.cell(row=r_idx, column=c_idx)
        cell.border = border
        if r_idx == 1:
            cell.fill = hdr1_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        elif r_idx == 2:
            cell.fill = hdr2_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        else:
            cell.font = body_font
            cell.alignment = Alignment(horizontal="left" if c_idx == 2 else "center", vertical="center")

ws.column_dimensions["A"].width = 12
ws.column_dimensions["B"].width = 34
ws.column_dimensions["C"].width = 8
ws.column_dimensions["D"].width = 10
for c_idx in range(5, col_ptr):
    ws.column_dimensions[get_column_letter(c_idx)].width = 8

ws.freeze_panes = "E3"
wb.save(OUT_XLSX)
print(f"OK: {row_ptr - 3} mac tek satir olarak '{OUT_XLSX}' dosyasina yazildi ({len(ordered_slots)} dilim).")
