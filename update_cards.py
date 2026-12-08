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
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join([line for line in lines if line])


def extract_leaf_span(row_html, class_name):
    m = re.search(
        rf'<(span|dd|p)\b[^>]*class="[^"]*\b{re.escape(class_name)}\b[^"]*"[^>]*>(.*?)</\1>',
        row_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return ""
    return clean_html_block(m.group(2))


def detect_spell_trap_type(row_html, attr_raw=""):
    """魔法・罠カードの正確な種類を判定する"""
    header_html = re.split(r'class="[^"]*\bbox_card_text\b', row_html, maxsplit=1)[0]

    # imgタグのalt/title/srcのファイル名もテキストとして展開する
    def expand_img(m):
        tag = m.group(0)
        alt_m = re.search(r'(?:alt|title)="([^"]+)"', tag, re.IGNORECASE)
        src_m = re.search(r'src="([^"]+)"', tag, re.IGNORECASE)
        parts = []
        if alt_m:
            parts.append(alt_m.group(1))
        if src_m:
            parts.append(src_m.group(1))
        return " " + " ".join(parts) + " "

    header_expanded = re.sub(r"<img[^>]*>", expand_img, header_html, flags=re.IGNORECASE)
    header_text = clean_html_block(header_expanded)

    # 1. 完成形ワードが直接ある場合
    m_full = re.search(
        r"(通常魔法|速攻魔法|永続魔法|装備魔法|フィールド魔法|儀式魔法|通常罠|永続罠|カウンター罠)",
        header_text,
    )
    if m_full:
        return f"【{m_full.group(1)}】"

    # 2. 魔法か罠かの大分類
    is_trap = ("罠" in attr_raw) or bool(re.search(r"(?:^|[\s【/])罠(?:$|[\s】/])|trap", header_text, re.IGNORECASE))
    is_spell = ("魔法" in attr_raw) or bool(re.search(r"(?:^|[\s【/])魔法(?:$|[\s】/])|spell", header_text, re.IGNORECASE))

    # 3. サブタイプ（速攻・永続・装備・フィールド・儀式・カウンター）
    sub_type = ""
    sub_patterns = [
        ("速攻", r"速攻|quickplay|quick"),
        ("永続", r"永続|continuous"),
        ("装備", r"装備|equip"),
        ("フィールド", r"フィールド|field"),
        ("儀式", r"儀式|ritual"),
        ("カウンター", r"カウンター|counter"),
    ]
    for label, pat in sub_patterns:
        if re.search(pat, header_text, re.IGNORECASE):
            sub_type = label
            break

    if is_trap:
        return f"【{sub_type}罠】" if sub_type else "【通常罠】"
    if is_spell:
        return f"【{sub_type}魔法】" if sub_type else "【通常魔法】"

    return "【魔法・罠】"


def parse_single_row_block(row_html):
    cid_m = re.search(r"cid=(\d+)", row_html)
    if not cid_m:
        return None
    cid = cid_m.group(1)

    name = re.sub(r"\s+", " ", extract_leaf_span(row_html, "card_name")).strip()
    ruby = re.sub(r"\s+", " ", extract_leaf_span(row_html, "card_ruby")).strip()
    if not name:
        return None

    if ruby.endswith(name) and ruby != name:
        ruby = ruby[: -len(name)].strip()

    # リンクマーカー検出
    link_markers = set()
    for m in re.finditer(r"link_marker[_-]?(\d)", row_html):
        if m.group(1) in LINK_DIR_MAP:
            link_markers.add(LINK_DIR_MAP[m.group(1)])

    # 各要素を独立抽出
    attr_raw = extract_leaf_span(row_html, "box_card_attribute")
    level_raw = extract_leaf_span(row_html, "box_card_level_rank")
    link_raw = extract_leaf_span(row_html, "box_card_linkmarker")
    species_raw = extract_leaf_span(row_html, "card_info_species_and_other_item")
    atk_raw = extract_leaf_span(row_html, "atk_power")
    def_raw = extract_leaf_span(row_html, "def_power")
    scale_raw = extract_leaf_span(row_html, "box_card_pen_scale")

    # ペンデュラム効果
    pen_effect_text = ""
    pen_m = re.search(
        r'class="[^"]*\bbox_card_pen_effect\b[^"]*"[^>]*>(.*?)(?=<(?:div|dd)\b[^>]*class="[^"]*\bbox_card_text\b)',
        row_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if pen_m:
        pen_effect_text = clean_html_block(pen_m.group(1))
        pen_effect_text = re.sub(r"^ペンデュラム効果\s*", "", pen_effect_text).strip()

    # メイン効果テキスト
    text_m = re.search(
        r'<(div|dd)\b[^>]*class="[^"]*\bbox_card_text\b[^"]*"[^>]*>(.*?)</\1>',
        row_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    card_text = clean_html_block(text_m.group(2)) if text_m else ""
    card_text = re.sub(r"^(?:モンスター効果|カードテキスト)\s*", "", card_text).strip()

    # モンスター用フォールバック抽出
    if not attr_raw:
        m_attr = re.search(r"(光属性|闇属性|地属性|水属性|炎属性|風属性|神属性|魔法|罠)", row_html)
        if m_attr:
            attr_raw = m_attr.group(1)
    if not level_raw and not link_raw:
        m_lv = re.search(r"(?:レベル|ランク)\s*(\d+)", row_html)
        if m_lv:
            level_raw = m_lv.group(1)
    if not link_raw:
        m_lk = re.search(r"リンク\s*(\d+)", row_html)
        if m_lk:
            link_raw = m_lk.group(1)
    if not species_raw:
        m_sp = re.search(r"【([^】]+(?:族|モンスター)[^】]*)】", row_html)
        if m_sp:
            species_raw = m_sp.group(1)
    if not atk_raw:
        m_atk = re.search(r"攻撃力\s*([0-9?？]+)", row_html)
        if m_atk:
            atk_raw = m_atk.group(1)
    if not def_raw and not link_raw:
        m_def = re.search(r"守備力\s*([0-9?？]+)", row_html)
        if m_def:
            def_raw = m_def.group(1)

    meta_header = ""
    stats_line = ""

    # ★最優先で魔法・罠を判定（「魔法」「罠」を含む、または種族・ATK・モンスター属性が一切ない）
    is_monster_attr = bool(re.search(r"(光|闇|地|水|炎|風|神)", attr_raw))
    if ("魔法" in attr_raw) or ("罠" in attr_raw) or (not is_monster_attr and not species_raw and not atk_raw):
        meta_header = detect_spell_trap_type(row_html, attr_raw)
    else:
        # モンスターカード
        parts = []

        # 1. リンク数 / レベル / ランク
        link_num = ""
        if link_raw:
            m_num = re.search(r"\d+", link_raw)
            if m_num:
                link_num = m_num.group(0)
                parts.append(link_num)
        elif level_raw:
            m_num = re.search(r"\d+", level_raw)
            if m_num:
                parts.append(m_num.group(0))

        # 2. 属性
        if attr_raw:
            m_a = re.search(r"(光|闇|地|水|炎|風|神)", attr_raw)
            if m_a:
                parts.append(m_a.group(1))

        # 3. 種族・種類
        if species_raw:
            if "【" in species_raw and "】" in species_raw:
                m_b = re.search(r"【([^】]+)】", species_raw)
                if m_b:
                    species_raw = m_b.group(1)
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
            m_atk_val = re.search(r"[0-9?？]+", atk_raw)
            if m_atk_val:
                stat_parts.append(f"ATK:{m_atk_val.group(0)}")
        if link_num:
            stat_parts.append(f"LINK-{link_num}")
        elif def_raw:
            m_def_val = re.search(r"[0-9?？]+", def_raw)
            if m_def_val:
                stat_parts.append(f"DEF:{m_def_val.group(0)}")
        stats_line = " ".join(stat_parts)

    # ペンデュラムスケール＆P効果の整形
    scale_num = ""
    if scale_raw:
        m_sc = re.search(r"\d+", scale_raw)
        if m_sc:
            scale_num = m_sc.group(0)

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
    logged_spell_samples = 0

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
                if logged_spell_samples < 3 and not formatted["stats"]:
                    log(f"  [魔法・罠サンプル] {formatted['name']} / meta:{formatted['meta']}")
                    logged_spell_samples += 1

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
