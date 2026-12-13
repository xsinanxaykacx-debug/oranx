import requests

url = "https://sportsbookv2.iddaa.com/sportsbook/events?st=0&type=1&version=0"
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.iddaa.com",
    "Referer": "https://www.iddaa.com/",
}

r = requests.get(url, headers=headers, timeout=15)
print("Status:", r.status_code, "Size:", len(r.text))
if r.status_code == 200:
    with open("fresh_events.json", "w", encoding="utf-8") as f:
        f.write(r.text)
    print("fresh_events.json kaydedildi.")