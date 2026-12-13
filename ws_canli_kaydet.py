import asyncio
import json
import os
import re
import time
import unicodedata
from datetime import datetime
from playwright.async_api import async_playwright

URL = "https://www.iddaa.com/program/canli/futbol"
ORANLAR_JSON = "futbol_oranlari.json"
LOG_PATH = "canli_ws_log.jsonl"
SNAPSHOT_PATH = "live_dom_snapshot.json"

KNOWN_ALIASES = {
    "sh bellmare": "shonan bellmare",
    "m yamagata": "montedio yamagata",
    "v-varen": "v-varen nagasaki",
    "r yamaguchi": "renofa yamaguchi",
    "m hollyhock": "mito hollyhock",
    "matsumoto y": "matsumoto yamaga",
    "wofoo se": "wofoo tai po",
    "u.s.v.": "usv",
}

STOP_TOKENS = {
    "fc", "sc", "cf", "ac", "bc", "fk", "sk", "nk", "afc", "cfc", "sv", "bv",
    "vfb", "vfl", "fsv", "tsg", "rc", "cd", "ud", "sd", "u19", "u21", "u23",
    "b", "ii", "k", "w", "women", "reserves", "youth"
}


def norm_text(txt: str) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFKD", str(txt))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace("ı", "i").replace("İ", "i")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s\-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return KNOWN_ALIASES.get(s, s)


def tokenize_team(name: str) -> set:
    n = norm_text(name)
    if not n:
        return set()
    parts = [p.strip("-") for p in re.split(r"[\s\-]+", n) if p.strip("-")]
    return {p for p in parts if len(p) >= 2 and p not in STOP_TOKENS}


def load_live_matches(json_path=ORANLAR_JSON):
    if not os.path.exists(json_path):
        return []
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        return []
    out = []
    for r in data:
        # Bu dosya bulten/futbol aday listesidir; s alanini canlilik filtresi
        # olarak kullanma. Canli olma kaniti DOM'da canli sayfada gorulmesidir.
        if isinstance(r, dict) and r.get("eid") is not None:
            ev = str(r.get("Ev") or "").strip()
            dep = str(r.get("Deplasman") or "").strip()
            if not ev or not dep:
                continue
            try:
                eid = int(r["eid"])
            except (TypeError, ValueError):
                continue
            out.append({
                "eid": eid,
                "ev": ev,
                "deplasman": dep,
                "ev_norm": norm_text(ev),
                "dep_norm": norm_text(dep),
                "ev_tok": tokenize_team(ev),
                "dep_tok": tokenize_team(dep),
            })
    return out


def match_dom_card_to_eid(card_text: str, live_matches: list):
    norm_card = norm_text(card_text)
    if not norm_card or not live_matches:
        return None

    card_words = set(re.findall(r"[a-z0-9]+", norm_card))
    best_eid = None
    best_score = 0.0

    for m in live_matches:
        score = 0.0
        ev_n, dep_n = m["ev_norm"], m["dep_norm"]
        ev_t, dep_t = m["ev_tok"], m["dep_tok"]

        if ev_n and ev_n in norm_card:
            score += 3.0
        elif ev_t:
            ov = len(ev_t & card_words)
            if ov > 0:
                score += 2.0 * (ov / len(ev_t))

        if dep_n and dep_n in norm_card:
            score += 3.0
        elif dep_t:
            ov = len(dep_t & card_words)
            if ov > 0:
                score += 2.0 * (ov / len(dep_t))

        has_ev = (ev_n and ev_n in norm_card) or bool(ev_t & card_words)
        has_dep = (dep_n and dep_n in norm_card) or bool(dep_t & card_words)
        if has_ev and has_dep:
            score += 2.5

        if score > best_score:
            best_score = score
            best_eid = m["eid"]

    return best_eid if best_score >= 5.0 else None



def has_live_evidence(card_text: str) -> bool:
    """Takim adlarinin gorunmesi tek basina canlilik kaniti degildir."""
    txt = str(card_text or "")
    if re.search(r"(?<!\\d)\\d{1,3}(?:\\s*\\+\\s*\\d{1,2})?\\s*['’′]", txt):
        return True
    normalized = norm_text(txt)
    return bool(re.search(r"\\b(canli|live|devre arasi|ilk yari|half time)\\b", normalized))


def append_log(record: dict, log_path=LOG_PATH):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


async def _collect_visible_items(page):
    return await page.evaluate("""() => {
        const lis = Array.from(document.querySelectorAll('li[class*="i_sw__"]'));
        return lis.map((li) => {
            const spans = Array.from(li.querySelectorAll('span i, span'))
                .map(el => (el.textContent || '').trim())
                .filter(Boolean);
            const parentTexts = [];
            let cur = li.parentElement;
            for (let d = 1; d <= 8 && cur; d++) {
                const t = (cur.innerText || '').replace(/\\s+/g, ' ').trim();
                if (t) parentTexts.push({ d, t });
                cur = cur.parentElement;
            }
            return {
                raw_text: (li.innerText || '').replace(/\\s+/g, ' ').trim(),
                spans,
                parents: parentTexts
            };
        });
    }""")


async def run_dom_score_capture(timeout_sec: int = 30):
    live_matches = load_live_matches()
    deadline = time.time() + timeout_sec
    collected_raw = 0
    best_by_eid = {}
    live_by_eid = {}
    unmatched_records = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(locale="tr-TR")
        page = await context.new_page()

        try:
            await page.goto(URL, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2000)

            # Sayfa sonuna kadar kademeli inip sonra yukarı çıkan tarama döngüsü
            for direction in ("down", "up"):
                steps = 0
                while time.time() < deadline and steps < 18:
                    steps += 1
                    items = await _collect_visible_items(page)
                    now_iso = datetime.now().isoformat()

                    for it in items:
                        raw_txt = it.get("raw_text") or ""
                        candidate_texts = [raw_txt]
                        for p_obj in (it.get("parents") or []):
                            d = p_obj.get("d", 99)
                            t = p_obj.get("t") or ""
                            if 2 <= d <= 6 and len(t) < 400:
                                candidate_texts.append(t)

                        # Once a card matches a bulletin event, it is live even if
                        # the score is absent or rendered outside the selected LI.
                        eid = None
                        chosen_ctx = raw_txt
                        for ctx_txt in candidate_texts:
                            eid = match_dom_card_to_eid(ctx_txt, live_matches)
                            if eid is not None:
                                chosen_ctx = ctx_txt
                                break

                        # Takim eslesmesi tek basina yeterli degil: ust kapsayici
                        # bultendeki/komsu maclari da icerebilir. Dakika veya acik
                        # canli etiketi yoksa maci canli snapshot'a alma.
                        if eid is not None and has_live_evidence(chosen_ctx):
                            live_by_eid[eid] = {
                                "eid": eid,
                                "ts": now_iso,
                                "raw_text": raw_txt,
                                "matched_context": chosen_ctx[:240],
                            }

                        # Score capture is optional and must not decide live status.
                        score_text = re.sub(
                            r"(?<!\d)\d{1,3}(?:\s*\+\s*\d{1,2})?\s*[\x27’′]",
                            " ", raw_txt, count=1
                        )
                        nums = re.findall(r"\b\d+\b", score_text)
                        if len(nums) < 2:
                            continue
                        ht_r, at_r = int(nums[0]), int(nums[1])
                        collected_raw += 1

                        minute_text = chosen_ctx or raw_txt
                        minute_match = re.search(
                            r"(?<!\d)(\d{1,3})(?:\s*\+\s*(\d{1,2}))?\s*[\x27’′]",
                            minute_text
                        )
                        minute_value = None
                        if minute_match:
                            minute_value = minute_match.group(1)
                            if minute_match.group(2):
                                minute_value += "+" + minute_match.group(2)
                        else:
                            stoppage_match = re.search(
                                r"(?<!\d)(90)\s*\+\s*(\d{1,2})?(?!\d)",
                                minute_text
                            )
                            if stoppage_match:
                                minute_value = "90"
                                if stoppage_match.group(2):
                                    minute_value += "+" + stoppage_match.group(2)

                        rec = {
                            "ts": now_iso,
                            "eid": eid,
                            "target": "domScore",
                            "data": {
                                "ht": {"r": ht_r},
                                "at": {"r": at_r},
                                "min": minute_value,
                                "raw_text": raw_txt,
                                "matched_context": chosen_ctx[:240],
                            },
                        }

                        if eid is not None:
                            best_by_eid[eid] = rec
                        else:
                            key = (ht_r, at_r, raw_txt)
                            if not any(
                                (u["data"]["ht"]["r"], u["data"]["at"]["r"], u["data"]["raw_text"]) == key
                                for u in unmatched_records
                            ):
                                unmatched_records.append(rec)

                    scroll_info = await page.evaluate("""(dir) => {
                        const step = 650;
                        const maxY = Math.max(0, document.body.scrollHeight - window.innerHeight);
                        if (dir === 'down') {
                            const nextY = Math.min(maxY, window.scrollY + step);
                            const atEnd = window.scrollY >= maxY - 10;
                            window.scrollTo(0, nextY);
                            return { y: window.scrollY, maxY, atEnd };
                        } else {
                            const nextY = Math.max(0, window.scrollY - step);
                            const atEnd = window.scrollY <= 10;
                            window.scrollTo(0, nextY);
                            return { y: window.scrollY, maxY, atEnd };
                        }
                    }""", direction)

                    await page.wait_for_timeout(650)
                    if scroll_info.get("atEnd"):
                        break

            for rec in best_by_eid.values():
                append_log(rec)
            for rec in unmatched_records:
                append_log(rec)

            # Panelin canlı listesini yalnızca bu taramada canlı sayfada görülen
            # ve takım adlarıyla eşleşen maçlardan üret.
            snapshot = {
                "ts": datetime.now().isoformat(),
                "matches": list(live_by_eid.values()),
            }
            tmp_path = SNAPSHOT_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as fp:
                json.dump(snapshot, fp, ensure_ascii=False)
            os.replace(tmp_path, SNAPSHOT_PATH)

        finally:
            await browser.close()

    matched_count = len(live_by_eid)
    total_written = matched_count + len(unmatched_records)
    print(
        f"[DOM] Taranan satır: {collected_raw} | Yazılan tekil kayıt: {total_written} "
        f"| eid eşleşen: {matched_count} / {len(live_matches)} canlı maç"
    )


if __name__ == "__main__":
    t0 = time.time()
    asyncio.run(run_dom_score_capture())
    print(f"[DOM] Süre: {time.time() - t0:.1f}s")
