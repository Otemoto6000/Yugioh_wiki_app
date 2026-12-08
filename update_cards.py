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


def log(msg):
    print(msg, flush=True)


def get_today_jst_str():
    return datetime.now(JST).strftime("%Y/%m/%d")


def create_opener():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = list(HEADERS.items())
    return opener


def http_get_text(opener, url, params=None, timeout=15):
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
        log(f"既存JSONの読み込み警告: {e}")
        return {}


def clean_html_block(raw_html):
    """<br>を改行に保ったままHTMLタグを除去し、各行の余分な空白を整理する"""
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join([line for line in lines if line])


def extract_by_class_until_next_box(row_html, class_name):
    """指定クラスの開始タグから、次の主要ボックス（box_card_ / card_info_ / atk_power / def_power / dd / div）の手前までを安全に抜く"""
    pattern = rf'<([a-z0-9]+)\b[^>]*class="[^"]*\b{re.escape(class_name)}\b[^"]*"[^>]*>(.*?)(?=<(?:div|dd)\b[^>]*class="[^"]*\b(?:box_card_|card_info_|atk_power|def_power|lr_icon)|</dd>|</div>)'
    m = re.search(pattern, row_html, flags=re.DOTALL | re.IGNORECASE)
    if not m:
        return ""
    return clean_html_block(m.group(2))


def parse_single_row_block(row_html):
    cid_m = re.search(r"cid=(\d+)", row_html)
    if not cid_m:
        return None
    cid = cid_m.group(1)

    name = re.sub(r"\s+", " ", extract_by_class_until_next_box(row_html, "card_name")).strip()
    ruby = re.sub(r"\s+", " ", extract_by_class_until_next_box(row_html, "card_ruby")).strip()
    if not name:
        return None

    # リンクマーカー検出（link_marker_1〜9 等）
    link_markers = set()
    for m in re.finditer(r"link_marker[_-]?(\d)", row_html):
        if m.group(1) in LINK_DIR_MAP:
            link_markers.add(LINK_DIR_MAP[m.group(1)])

    # 各パーツを独立抽出（互いに飲み込まれない構造）
    attr_raw = extract_by_class_until_next_box(row_html, "box_card_attribute")
    level_raw = extract_by_class_until_next_box(row_html, "box_card_level_rank")
    link_raw = extract_by_class_until_next_box(row_html, "box_card_linkmarker")
    species_raw = extract_by_class_until_next_box(row_html, "card_info_species_and_other_item")
    effect_type_raw = extract_by_class_until_next_box(row_html, "box_card_effect")
    atk_raw = extract_by_class_until_next_box(row_html, "atk_power")
    def_raw = extract_by_class_until_next_box(row_html, "def_power")
    scale_raw = extract_by_class_until_next_box(row_html, "box_card_pen_scale")

    # ペンデュラム効果（box_card_pen_effect から box_card_text の手前まで）
    pen_m = re.search(
        r'class="[^"]*\bbox_card_pen_effect\b[^"]*"[^>]*>(.*?)(?=<(?:div|dd)\b[^>]*class="[^"]*\bbox_card_text\b|</dd>|</div>)',
        row_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    pen_effect_text = clean_html_block(pen_m.group(1)) if pen_m else ""

    # メイン効果テキスト（box_card_text から 閉じタグまで）
    text_m = re.search(
        r'class="[^"]*\bbox_card_text\b[^"]*"[^>]*>(.*?)</(?:div|dd)>',
        row_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    card_text = clean_html_block(text_m.group(1)) if text_m else ""

    # 念のため：種族欄に効果テキストが混入していた場合は【...】の最初の括弧内だけを切り出す
    if "【" in species_raw and "】" in species_raw:
        sp_bracket = re.search(r"【([^】]+)】", species_raw)
        if sp_bracket:
            species_raw = sp_bracket.group(1)

    meta_header = ""
    stats_line = ""

    # 魔法・罠判定（属性・種族・ATKがすべて空の場合）
    if not attr_raw and not species_raw and not atk_raw:
        clean_eff = re.sub(r"\s+", "", effect_type_raw)
        if clean_eff:
            meta_header = f"【{clean_eff}】"
        else:
            # テキスト先頭に「通常魔法」「速攻魔法」「永続罠」等が含まれる場合の救済
            m_st = re.search(r"(通常魔法|速攻魔法|永続魔法|装備魔法|フィールド魔法|儀式魔法|通常罠|永続罠|カウンター罠)", row_html)
            meta_header = f"【{m_st.group(1)}】" if m_st else "【魔法・罠】"
    else:
        # モンスターカード
        parts = []

        # 1. リンク数 / レベル / ランク
        link_num = ""
        if link_raw:
            link_num = re.sub(r"[^0-9]", "", link_raw)
            if link_num:
                parts.append(link_num)
        elif level_raw:
            lr_num = re.sub(r"[^0-9]", "", level_raw)
            if lr_num:
                parts.append(lr_num)

        # 2. 属性（例: 光属性 -> 光）
        if attr_raw:
            attr_clean = re.sub(r"属性$", "", re.sub(r"\s+", "", attr_raw)).strip()
            if attr_clean:
                parts.append(attr_clean)

        # 3. 種族・種類（例: 魔法使い族／効果 -> 魔法使い族/効果）
        if species_raw:
            cleaned_sp = species_raw.strip("【】[]()（） \n\t")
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
        if atk_raw:
            atk_clean = re.sub(r"^攻撃力\s*", "", re.sub(r"\s+", "", atk_raw)).strip()
            stat_parts.append(f"ATK:{atk_clean}")
        if link_num:
            stat_parts.append(f"LINK-{link_num}")
        elif def_raw:
            def_clean = re.sub(r"^守備力\s*", "", re.sub(r"\s+", "", def_raw)).strip()
            stat_parts.append(f"DEF:{def_clean}")
        stats_line = " ".join(stat_parts)

    # ペンデュラムスケール＆P効果の整形
    scale_num = re.sub(r"[^0-9]", "", scale_raw) if scale_raw else ""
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
    log("初期セッション確立中...")
    try:
        http_get_text(opener, BASE_URL, params={"request_locale": "ja"}, timeout=15)
        log("初期セッション確立成功")
    except Exception as e:
        log(f"初期セッション確立エラー: {e}")
        return {}

    cards = {}
    page = 1
    rp = 100
    max_pages_guard = 180

    while page <= max_pages_guard:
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
            html_text = http_get_text(opener, BASE_URL, params=params, timeout=15)
        except Exception as e:
            log(f"一覧取得エラー (page={page}): {e}")
            break

        row_blocks = re.split(r'<div[^>]*class="[^"]*\bt_row\b[^"]*"[^>]*>', html_text)[1:]

        if not row_blocks:
            log(f"page {page}: カード行が見つからないため終了します。")
            break

        prev_total = len(cards)
        parsed_in_page = 0
        for block in row_blocks:
            formatted = parse_single_row_block(block)
            if formatted:
                cards[formatted["id"]] = formatted
                parsed_in_page += 1

        newly_added = len(cards) - prev_total
        log(f"取得 page {page}: ブロック{len(row_blocks)}件 / 解析{parsed_in_page}件 / 新規{newly_added}件 (累計 {len(cards)}件)")

        if newly_added == 0:
            log("全ページの取得が完了しました。")
            break

        page += 1
        time.sleep(0.5)

    return cards


def main():
    log("=== 更新処理を開始します ===")
    today_str = get_today_jst_str()
    existing_map = load_existing_cards()
    is_initial_db = len(existing_map) < 1000
    log(f"既存カードデータ数: {len(existing_map)}件")

    latest_cards = fetch_all_cards_from_list()

    if len(latest_cards) < 10000:
        log(f"エラー: 取得件数が少なすぎます ({len(latest_cards)}件)。既存データを保護するため終了します。")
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
    log(f"全カード数: {len(merged_cards)}件 / 今回新規追加: {new_count}件")

    with open(CARDS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(merged_cards, f, ensure_ascii=False, separators=(",", ":"))

    log("cards.json の保存が完了しました！")


if __name__ == "__main__":
    main()
