import html
import http.cookiejar
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CARDS_JSON_PATH = "cards.json"
BASE_URL = "https://www.db.yugioh-card.com/yugiohdb/card_search.action"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Referer": "https://www.db.yugioh-card.com/yugiohdb/card_search.action?request_locale=ja",
}

JST = timezone(timedelta(hours=9))

LINK_DIR_MAP = {
    "4": "←",
    "7": "↖",
    "8": "↑",
    "9": "↗",
    "6": "→",
    "3": "↘",
    "2": "↓",
    "1": "↙",
}
CLOCKWISE_DIRS = ["←", "↖", "↑", "↗", "→", "↘", "↓", "↙"]


def get_today_jst_str():
    return datetime.now(JST).strftime("%Y/%m/%d")


def create_opener():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = list(HEADERS.items())
    return opener


def http_get_text(opener, url, params=None, timeout=30):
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


def clean_text_with_newlines(raw_html):
    text = html.unescape(raw_html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join([line for line in lines if line])


def extract_span_text(block_html, class_name):
    """<span>でも<div>でも指定クラスの中身を確実に抜く"""
    m = re.search(
        rf'class="[^"]*\b{re.escape(class_name)}\b[^"]*"[^>]*>(.*?)</(?:span|div|dd|dt|p|strong|b)>',
        block_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return ""
    return clean_text_with_newlines(m.group(1))


def parse_row_card(row_html):
    """検索一覧1行分のHTMLから、カード名・ルビ・種類・ステータス・テキストを丸ごと抽出する"""
    cid_match = re.search(r"cid=(\d+)", row_html)
    if not cid_match:
        return None
    cid = cid_match.group(1)

    name = re.sub(r"\s+", " ", extract_span_text(row_html, "card_name")).strip()
    ruby = re.sub(r"\s+", " ", extract_span_text(row_html, "card_ruby")).strip()
    if not name:
        return None

    # 属性・レベル・ランク・リンク・種族・攻撃力・守備力・魔法罠種別・Pスケールを抽出
    attr_val = extract_span_text(row_html, "box_card_attribute")
    level_rank_val = extract_span_text(row_html, "box_card_level_rank")
    link_val_raw = extract_span_text(row_html, "box_card_linkmarker")
    species_val = extract_span_text(row_html, "card_info_species_and_other_item")
    atk_val = extract_span_text(row_html, "atk_power")
    def_val = extract_span_text(row_html, "def_power")
    effect_type_val = extract_span_text(row_html, "box_card_effect")
    scale_val_raw = extract_span_text(row_html, "box_card_pen_scale")
    pen_effect_text = extract_span_text(row_html, "box_card_pen_effect")
    card_text = extract_span_text(row_html, "box_card_text")

    # リンクマーカーの矢印（link_marker_1〜9 等）を検出
    link_markers = set()
    for m in re.finditer(r"link_marker[_-]?(\d)", row_html):
        if m.group(1) in LINK_DIR_MAP:
            link_markers.add(LINK_DIR_MAP[m.group(1)])

    meta_header = ""
    stats_line = ""

    # 魔法・罠カード（属性も種族もない場合）
    if not attr_val and not species_val:
        clean_eff = re.sub(r"\s+", "", effect_type_val)
        if clean_eff:
            meta_header = f"【{clean_eff}】"
        else:
            meta_header = "【魔法・罠】"
    else:
        # モンスターカード
        parts = []

        # 1. レベル / ランク / リンク数
        link_num = ""
        if link_val_raw:
            link_num = re.sub(r"[^0-9]", "", link_val_raw)
            if link_num:
                parts.append(link_num)
        elif level_rank_val:
            lr_num = re.sub(r"[^0-9]", "", level_rank_val)
            if lr_num:
                parts.append(lr_num)

        # 2. 属性（例: 光属性 -> 光）
        if attr_val:
            parts.append(re.sub(r"属性$", "", attr_val).strip())

        # 3. 種族・種類（例: 【魔法使い族／効果】 -> 魔法使い族/効果）
        if species_val:
            cleaned_sp = species_val.strip("【】[]()（） \n\t")
            sp_list = [s.strip() for s in re.split(r"[／/]", cleaned_sp) if s.strip()]
            ordered_arrows = "".join([d for d in CLOCKWISE_DIRS if d in link_markers])
            formatted_sp = []
            for sp in sp_list:
                if sp == "リンク" and ordered_arrows:
                    formatted_sp.append(f"リンク（{ordered_arrows}）")
                else:
                    formatted_sp.append(sp)
            parts.extend(formatted_sp)

        if parts:
            meta_header = f"【{'/'.join(parts)}】"

        # 4. ATK / DEF / LINK
        stat_parts = []
        if atk_val:
            atk_clean = re.sub(r"^攻撃力\s*", "", atk_val).strip()
            stat_parts.append(f"ATK:{atk_clean}")
        if link_num:
            stat_parts.append(f"LINK-{link_num}")
        elif def_val:
            def_clean = re.sub(r"^守備力\s*", "", def_val).strip()
            stat_parts.append(f"DEF:{def_clean}")
        stats_line = " ".join(stat_parts)

    # ペンデュラムスケール＆P効果の整形
    scale_num = re.sub(r"[^0-9]", "", scale_val_raw) if scale_val_raw else ""
    full_text = card_text
    if pen_effect_text or scale_num:
        scale_label = f"【スケール{scale_num}/P効果】" if scale_num else "【P効果】"
        p_part = f"{scale_label}\n{pen_effect_text}" if pen_effect_text else scale_label
        m_part = f"【モンスター効果】\n{card_text}" if card_text else ""
        full_text = "\n".join([p for p in [p_part, m_part] if p])

    return {
        "id": cid,
        "name": name,
        "ruby": ruby,
        "meta": meta_header,
        "text": full_text,
        "stats": stats_line,
    }


def fetch_all_cards_from_list():
    opener = create_opener()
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

        rows = re.split(r'<div[^>]*class="[^"]*\bt_row\b[^"]*"[^>]*>', html_text)[1:]
        if not rows:
            break

        added_in_page = 0
        for row in rows:
            parsed = parse_row_card(row)
            if parsed:
                cards[parsed["id"]] = parsed
                added_in_page += 1

        print(f"取得 page {page}: {added_in_page}件 (累計 {len(cards)}件)")
        if added_in_page < rp:
            break

        page += 1
        time.sleep(0.25)

    return cards


def main():
    today_str = get_today_jst_str()
    existing_map = load_existing_cards()
    is_initial_db = len(existing_map) < 1000

    print("公式DBから全カードのステータス・テキストを一括取得中...")
    latest_cards = fetch_all_cards_from_list()

    if len(latest_cards) < 10000:
        print(f"エラー: 取得件数が少なすぎます ({len(latest_cards)}件)。既存データを保護するため終了します。")
        return

    merged_cards = []
    new_count = 0

    for cid, item in latest_cards.items():
        if cid in existing_map:
            old = existing_map[cid]
            added_date = old.get("added_date", "2026/12/03")
        else:
            new_count += 1
            added_date = "2026/12/03" if is_initial_db else today_str

        merged_cards.append({
            "id": cid,
            "name": item["name"],
            "ruby": item["ruby"],
            "added_date": added_date,
            "meta": item["meta"],
            "text": item["text"],
            "stats": item["stats"],
        })

    merged_cards.sort(key=lambda x: int(x["id"]) if str(x["id"]).isdigit() else 0, reverse=True)
    print(f"全カード数: {len(merged_cards)}件 / 今回新規追加: {new_count}件")

    with open(CARDS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(merged_cards, f, ensure_ascii=False, separators=(",", ":"))

    print("cards.json の保存が完了しました！")


if __name__ == "__main__":
    main()
