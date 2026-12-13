def compute_signal(row, prev_hist=None, threshold=0.25):
    m1 = _to_float_or_none(row.get("ms_1"))
    m0 = _to_float_or_none(row.get("ms_0"))
    m2 = _to_float_or_none(row.get("ms_2"))

    if m1 is None and m0 is None and m2 is None:
        return "ASKI"

    tags = []

    for label, val in (("MS1", m1), ("MS0", m0), ("MS2", m2)):
        if val is not None and val <= 1.05:
            tags.append(f"1.00 ({label})")

    if prev_hist:
        for label, cur_v, prev_k in (
            ("MS1", m1, "ms_1"),
            ("MS0", m0, "ms_0"),
            ("MS2", m2, "ms_2"),
        ):
            prev_v = _to_float_or_none(prev_hist.get(prev_k))
            if cur_v is not None and prev_v is not None:
                diff = cur_v - prev_v
                if abs(diff) >= threshold:
                    yon = "DUSUS" if diff < 0 else "ARTIS"
                    tags.append(f"KIRILMA {label} ({yon} {diff:+.2f})")

    return " | ".join(tags) if tags else "-"