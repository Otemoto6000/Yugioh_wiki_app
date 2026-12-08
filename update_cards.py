import json
import re
import time
import urllib.parse
import urllib.request
from bs4 import BeautifulSoup

BASE_URL = "https://www.db.yugioh-card.com/yugiohdb/card_search.action"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

def fetch_page(page_num):
    params = {
        "ope": "1",
        "sess": "1",
        "rp": "100",  # 1ページに100件表示
        "page": str(page_num),
        "request_locale": "ja",
    }
    url = f"{BASE_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read().decode("utf-8", errors="ignore")

def main():
    cards = []
    seen_cids = set()
    page = 1

    print("カードデータの取得を開始するっす...")

    while True:
        try:
            html = fetch_page(page)
        except Exception as e:
            print(f"{page}ページ目の取得でエラーが発生: {e}")
            break

        soup = BeautifulSoup(html, "html.parser")
        rows = soup.select("div.t_row")

        if not rows:
            print(f"{page}ページ目にデータがないため終了するっす。")
            break

        added_in_page = 0
        for row in rows:
            name_el = row.select_one("span.card_name")
            ruby_el = row.select_one("span.card_ruby")
            link_el = row.select_one("input.link_value")

            if not name_el:
                continue

            name = name_el.get_text(strip=True)
            ruby = ruby_el.get_text(strip=True) if ruby_el else ""
            
            cid = ""
            if link_el and link_el.has_attr("value"):
                m = re.search(r"cid=(\d+)", link_el["value"])
                if m:
                    cid = m.group(1)

            # 重複チェック
            unique_key = cid if cid else name
            if unique_key in seen_cids:
                continue
            seen_cids.add(unique_key)

            cards.append({
                "id": cid,
                "name": name,
                "ruby": ruby
            })
            added_in_page += 1

        print(f"ページ {page} 完了: +{added_in_page}枚 (累計 {len(cards)}枚)")

        # 1ページあたりの件数が100未満なら最終ページとみなす
        if len(rows) < 100:
            break

        page += 1
        # サーバーに負荷をかけないよう1.5秒待機
        time.sleep(1.5)

    # データを取得できた場合のみ上書き保存（エラー時に空ファイルになるのを防ぐ）
    if len(cards) > 1000:
        with open("cards.json", "w", encoding="utf-8") as f:
            json.dump(cards, f, ensure_ascii=False, separators=(",", ":"))
        print(f"保存完了！合計 {len(cards)} 枚のデータを cards.json に書き出したっす。")
    else:
        print("取得枚数が少なすぎるため、保存をスキップしたっす。")

if __name__ == "__main__":
    main()