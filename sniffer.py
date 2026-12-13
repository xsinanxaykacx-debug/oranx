import json
import re
from playwright.sync_api import sync_playwright

def yakala():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            locale="tr-TR",
        )
        page = context.new_page()
        sayac = 0

        def on_ws(ws):
            print(f"[WS AÇILDI] {ws.url}")
            ws.on("framereceived", lambda payload: print(f"[WS VERİ] {str(payload)[:200]}"))

        def on_response(response):
            nonlocal sayac
            url = response.url
            status = response.status
            ct = response.headers.get("content-type", "")

            if status == 200 and ("json" in ct or "api" in url or "sportsbook" in url or "event" in url or "live" in url):
                try:
                    text = response.text()
                    if len(text) > 500 and text.strip().startswith(("{", "[")):
                        sayac += 1
                        dosya = f"cap_{sayac}.json"
                        with open(dosya, "w", encoding="utf-8") as f:
                            f.write(text)
                        print(f"[{dosya}] ({len(text)} bayt) -> {url}")
                except Exception:
                    pass

        page.on("websocket", on_ws)
        page.on("response", on_response)

        print("Ana sayfa açılıyor: https://www.iddaa.com")
        page.goto("https://www.iddaa.com", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        try:
            canli_btn = page.get_by_text(re.compile(r"^CANLI", re.I)).first
            canli_btn.click(timeout=5000)
            print("[OK] CANLI sekmesine tıklandı.")
        except Exception:
            print("[BİLGİ] Otomatik tıklama geçildi; tarayıcıda üst menüden CANLI sekmesine tıkla.")

        print("Ağ trafiği 25 saniye dinleniyor...")
        page.wait_for_timeout(25000)
        browser.close()

if __name__ == "__main__":
    yakala()
