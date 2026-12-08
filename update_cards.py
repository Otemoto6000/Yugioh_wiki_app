import html
import http.cookiejar
import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

CARDS_JSON_PATH = "cards.json"
BASE_URL = "https://www.db.yugioh-card.com/yugiohdb/card_search.action"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Referer": "https://www.db.yugioh-card.com/yugiohdb/card_search.action?request_locale=ja",
}

MAX_DETAIL_FETCH_PER_RUN = 1500
MAX_WORKERS = 8

JST = timezone(timedelta(hours=9))


def get_today_jst_str():
    return datetime.now(JST).strftime("%Y/%m/%d")


def create_opener():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = list(HEADERS.items())
    return opener


def http_get_text(opener, url, params=None, timeout=25):
    if params:
        query = urllib.parse.urlencode(params)
        url = f"{url}?{query}"
    with opener.open(url, timeout=timeout) as res:
        return res.read().decode("utf-8", errors="replace")


def load_existing_cards():
    if not os.path.exists(CARDS_JSON_PATH):
        return {}
    try:
        with open(CARDS_JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {str(item["id"]): item for item in data if "id" in item}
    except Exception as e:
        print(f"既存JSONの読み込み警告: {e}")
        return {}


def strip_tags(raw_html):
    text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def fetch_all_card_basics():
    """公式DBの検索一覧から全カードのID・カード名・ふりがなを取得する"""
    opener = create_opener()

    # 初回アクセスで日本語セッションCookieを確立する
    try:
        http_get_text(opener, BASE_URL, params={"request_locale": "ja"}, timeout=30)
    except Exception as e:
        print(f"初期セッション確立エラー: {e}")

    cards = {}
    page = 1
    rp = 100

    while True:
        params = {
            "ope": "1",
            "sess": "1",
            "rp": str(rp),
            "page": str(page),
            "sort": "1",
            "stype": "1",
            "othercon": "2",
            "request_locale": "ja",
        }
        try:
            html_text = http_get_text(opener, BASE_URL, params=params, timeout=30)
        except Exception as e:
            print(f"一覧取得エラー (page={page}): {e}")
            break

        # 各カード行（t_row）を分割抽出
        rows = re.split(r'<div[^>]*class="[^"]*\bt_row\b[^"]*"[^>]*>', html_text)[1:]
        if not rows:
            break

        added_in_page = 0
        for row in rows:
            cid_match = re.search(r'cid=(\d+)', row)
            name_match = re.search(r'class="[^"]*\bcard_name\b[^"]*"[^>]*>(.*?)</', row, flags=re.DOTALL)
            ruby_match = re.search(r'class="[^"]*\bcard_ruby\b[^"]*"[^>]*>(.*?)</', row, flags=re.DOTALL)

            if not cid_match or not name_match:
                continue

            cid = cid_match.group(1)
            name = re.sub(r"\s+", " ", strip_tags(name_match.group(1))).strip()
            ruby = re.sub(r"\s+", " ", strip_tags(ruby_match.group(1))).strip() if ruby_match else ""

            if name:
                cards[cid] = {
                    "id": cid,
                    "name": name,
                    "ruby": ruby,
                }
                added_in_page += 1

        print(f"一覧取得 page {page}: {added_in_page}件 (累計 {len(cards)}件)")
        if added_in_page < rp:
            break

        page += 1
        time.sleep(0.3)

    return cards


def parse_detail_html(html_text):
    """公式DBの個別カードHTMLから meta / text / stats を抽出する"""
    items = {}

    for box_match in re.finditer(r'<div[^>]*class="[^"]*\bitem_box\b[^"]*"[^>]*>(.*?)</div>\s*</div>', html_text, flags=re.DOTALL):
        block = box_match.group(1)
        t_m = re.search(r'class="[^"]*\bitem_box_title\b[^"]*"[^>]*>(.*?)</div>', block, flags=re.DOTALL)
        v_m = re.search(r'class="[^"]*\bitem_box_value\b[^"]*"[^>]*>(.*?)</div>', block, flags=re.DOTALL)
        if t_m and v_m:
            key = re.sub(r"\s+", " ", strip_tags(t_m.group(1))).strip()
            val = re.sub(r"\s+", " ", strip_tags(v_m.group(1))).strip()
            items[key] = val

    card_text = ""
    pendulum_text = ""
    for tbox_match in re.finditer(r'<div[^>]*class="[^"]*\bitem_box_text\b[^"]*"[^>]*>(.*?)</div>\s*</div>', html_text, flags=re.DOTALL):
        block = tbox_match.group(1)
        title_m = re.search(r'class="[^"]*\btext_title\b[^"]*"[^>]*>(.*?)</div>', block, flags=re.DOTALL)
        title_str = strip_tags(title_m.group(1)).strip() if title_m else ""

        body_html = block[title_m.end():] if title_m else block
        raw_body = strip_tags(body_html)
        lines = [line.strip() for line in raw_body.split("\n") if line.strip()]
        body_str = "\n".join(lines)

        if "ペンデュラム" in title_str:
            pendulum_text = body_str
        elif "テキスト" in title_str:
            card_text = body_str

    meta_header = ""
    stats_line = ""
    scale_num = ""

    if "ペンデュラムスケール" in items:
        scale_num = re.sub(r"[^0-9]", "", items["ペンデュラムスケール"]) or items["ペンデュラムスケール"]

    if "効果" in items and "属性" not in items:
        meta_header = f"【{items['効果']}】"
    elif "属性" in items or "種族" in items:
        parts = []

        if "レベル" in items:
            parts.append(re.sub(r"[^0-9]", "", items["レベル"]) or items["レベル"])
        elif "ランク" in items:
            parts.append(f"ランク{re.sub(r'[^0-9]', '', items['ランク']) or items['ランク']}")
        elif "リンク" in items:
            parts.append(f"LINK-{re.sub(r'[^0-9]', '', items['リンク']) or items['リンク']}")

        if "属性" in items:
            parts.append(re.sub(r"属性$", "", items["属性"]))

        if "種族" in items:
            species_parts = [s.strip() for s in re.split(r"[／/]", items["種族"]) if s.strip()]
            parts.extend(species_parts)

        if parts:
            meta_header = f"【{'/'.join(parts)}】"

        stat_parts = []
        if "攻撃力" in items:
            stat_parts.append(f"ATK:{items['攻撃力']}")
        if "守備力" in items:
            stat_parts.append(f"DEF:{items['守備力']}")
        stats_line = " ".join(stat_parts)

    full_text = card_text
    if pendulum_text or scale_num:
        scale_label = f"【スケール{scale_num}/P効果】" if scale_num else "【P効果】"
        p_part = f"{scale_label}\n{pendulum_text}" if pendulum_text else scale_label
        m_part = f"【モンスター効果】\n{card_text}" if card_text else ""
        full_text = "\n".join([p for p in [p_part, m_part] if p])

    if not meta_header and not full_text:
        return None

    return {
        "meta": meta_header,
        "text": full_text,
        "stats": stats_line,
    }


def fetch_single_card_detail(cid):
    opener = create_opener()
    params = {
        "ope": "2",
        "cid": str(cid),
        "request_locale": "ja",
    }
    for attempt in range(2):
        try:
            html_text = http_get_text(opener, BASE_URL, params=params, timeout=20)
            parsed = parse_detail_html(html_text)
            if parsed:
                return cid, parsed
        except Exception:
            pass
        time.sleep(0.5)
    return cid, None


def main():
    today_str = get_today_jst_str()
    existing_map = load_existing_cards()
    # 前回のエラーで1件だけになっていた場合は初期状態扱いにする
    is_initial_db = len(existing_map) < 1000

    print("公式DBから最新カード一覧を取得中...")
    latest_basics = fetch_all_card_basics()

    # 安全装置：10,000件未満しか取れなかった場合は異常とみなして上書きしない
    if len(latest_basics) < 10000:
        print(f"エラー: 取得件数が少なすぎます ({len(latest_basics)}件)。既存データを保護するため終了します。")
        return

    merged_cards = []
    new_count = 0

    for cid, basic in latest_basics.items():
        if cid in existing_map:
            old = existing_map[cid]
            card_entry = {
                "id": cid,
                "name": basic["name"],
                "ruby": basic["ruby"] or old.get("ruby", ""),
                "added_date": old.get("added_date", "2026/12/03"),
            }
            if "meta" in old:
                card_entry["meta"] = old["meta"]
            if "text" in old:
                card_entry["text"] = old["text"]
            if "stats" in old:
                card_entry["stats"] = old["stats"]
        else:
            new_count += 1
            card_entry = {
                "id": cid,
                "name": basic["name"],
                "ruby": basic["ruby"],
                "added_date": "2026/12/03" if is_initial_db else today_str,
            }
        merged_cards.append(card_entry)

    # IDの降順（新しいカード順）に並べる
    merged_cards.sort(key=lambda x: int(x["id"]) if str(x["id"]).isdigit() else 0, reverse=True)
    print(f"全カード数: {len(merged_cards)}件 / 今回新規追加: {new_count}件")

    # 詳細テキストが未取得のカードをピックアップ（最新カードから優先）
    targets = [c for c in merged_cards if not c.get("meta") and not c.get("text")]
    print(f"詳細テキスト未取得の残り枚数: {len(targets)}件")

    if targets:
        batch = targets[:MAX_DETAIL_FETCH_PER_RUN]
        print(f"今回のバッチで {len(batch)}件 の詳細テキストを取得します...")
        card_by_id = {c["id"]: c for c in merged_cards}

        completed = 0
        success = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(fetch_single_card_detail, c["id"]): c["id"] for c in batch}
            for future in as_completed(futures):
                cid, detail = future.result()
                completed += 1
                if detail:
                    card_by_id[cid]["meta"] = detail["meta"]
                    card_by_id[cid]["text"] = detail["text"]
                    card_by_id[cid]["stats"] = detail["stats"]
                    success += 1
                if completed % 200 == 0 or completed == len(batch):
                    print(f"進捗: {completed}/{len(batch)}件 (成功: {success}件)")

    with open(CARDS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(merged_cards, f, ensure_ascii=False, separators=(",", ":"))

    print("cards.json の保存が完了しました！")


if __name__ == "__main__":
    main()
