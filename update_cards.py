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
from html.parser import HTMLParser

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


def clean_text_with_newlines(raw_html):
    text = html.unescape(raw_html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join([line for line in lines if line])


class CardDetailHTMLParser(HTMLParser):
    """公式DBの詳細ページHTMLから全項目（item_box / item_box_text / リンクマーカー）を漏れなく抽出"""
    def __init__(self):
        super().__init__()
        self.div_stack = []
        self.current_box_type = None
        self.box_depth = 0

        self.in_title = False
        self.title_depth = 0
        self.title_buf = []

        self.in_value = False
        self.value_depth = 0
        self.value_buf = []

        self.box_all_buf = []
        self.items = {}
        self.text_boxes = []
        self.link_markers = set()

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        cls_str = attr_dict.get("class", "")
        classes = set(cls_str.split())

        if tag == "div":
            self.div_stack.append(classes)
            if self.current_box_type is None:
                if "item_box" in classes:
                    self.current_box_type = "item_box"
                    self.box_depth = len(self.div_stack)
                    self.title_buf = []
                    self.value_buf = []
                    self.box_all_buf = []
                elif "item_box_text" in classes:
                    self.current_box_type = "item_box_text"
                    self.box_depth = len(self.div_stack)
                    self.title_buf = []
                    self.box_all_buf = []
            else:
                if "item_box_title" in classes or "text_title" in classes:
                    self.in_title = True
                    self.title_depth = len(self.div_stack)
                elif "item_box_value" in classes:
                    self.in_value = True
                    self.value_depth = len(self.div_stack)

        elif tag == "br":
            if self.in_value:
                self.value_buf.append("\n")
            if self.current_box_type is not None and not self.in_title:
                self.box_all_buf.append("\n")

        # リンクマーカー検出（link_marker_1〜9 / link_marker1〜9 / img src）
        target_str = cls_str + " " + attr_dict.get("src", "")
        if "link_marker" in target_str:
            for m in re.finditer(r"link_marker[_-]?(\d)", target_str):
                if m.group(1) in LINK_DIR_MAP:
                    self.link_markers.add(LINK_DIR_MAP[m.group(1)])

    def handle_endtag(self, tag):
        if tag == "div" and self.div_stack:
            depth = len(self.div_stack)
            if self.in_title and depth == self.title_depth:
                self.in_title = False
            if self.in_value and depth == self.value_depth:
                self.in_value = False

            if self.current_box_type is not None and depth == self.box_depth:
                title_str = re.sub(r"\s+", " ", "".join(self.title_buf)).strip()
                if self.current_box_type == "item_box":
                    # item_box_value があればそれを優先、なければタイトル以外のテキスト全体を採用
                    raw_val = "".join(self.value_buf) if self.value_buf else "".join(self.box_all_buf)
                    val_str = clean_text_with_newlines(raw_val)
                    if title_str and val_str:
                        self.items[title_str] = val_str
                elif self.current_box_type == "item_box_text":
                    body_str = clean_text_with_newlines("".join(self.box_all_buf))
                    self.text_boxes.append((title_str, body_str))

                self.current_box_type = None
                self.box_depth = 0

            self.div_stack.pop()

    def handle_data(self, data):
        if self.in_title:
            self.title_buf.append(data)
        else:
            if self.in_value:
                self.value_buf.append(data)
            if self.current_box_type is not None:
                self.box_all_buf.append(data)


def fetch_all_card_basics():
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
            cid_match = re.search(r"cid=(\d+)", row)
            name_match = re.search(r'class="[^"]*\bcard_name\b[^"]*"[^>]*>(.*?)</', row, flags=re.DOTALL)
            ruby_match = re.search(r'class="[^"]*\bcard_ruby\b[^"]*"[^>]*>(.*?)</', row, flags=re.DOTALL)

            if not cid_match or not name_match:
                continue

            cid = cid_match.group(1)
            name = re.sub(r"\s+", " ", clean_text_with_newlines(name_match.group(1))).strip()
            ruby = re.sub(r"\s+", " ", clean_text_with_newlines(ruby_match.group(1))).strip() if ruby_match else ""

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
    parser = CardDetailHTMLParser()
    parser.feed(html_text)

    items = parser.items
    card_text = ""
    pendulum_text = ""

    for title_str, body_str in parser.text_boxes:
        if "ペンデュラム" in title_str:
            pendulum_text = body_str
        elif "テキスト" in title_str:
            card_text = body_str

    meta_header = ""
    stats_line = ""
    scale_num = ""

    if "ペンデュラムスケール" in items:
        scale_num = re.sub(r"[^0-9]", "", items["ペンデュラムスケール"]) or items["ペンデュラムスケール"]

    # 魔法・罠カード判定（「効果」項目のみあり、「属性」「種族」がない場合）
    if "効果" in items and "属性" not in items and "種族" not in items:
        meta_header = f"【{items['効果']}】"
    # モンスターカード判定
    elif "属性" in items or "種族" in items:
        parts = []

        # 1. レベル / ランク / リンク数
        link_val = ""
        if "レベル" in items:
            parts.append(re.sub(r"[^0-9]", "", items["レベル"]) or items["レベル"])
        elif "ランク" in items:
            parts.append(re.sub(r"[^0-9]", "", items["ランク"]) or items["ランク"])
        elif "リンク" in items:
            link_val = re.sub(r"[^0-9]", "", items["リンク"]) or items["リンク"]
            parts.append(link_val)

        # 2. 属性（例: 光属性 -> 光）
        if "属性" in items:
            parts.append(re.sub(r"属性$", "", items["属性"]))

        # 3. 種族・カード種類（例: ドラゴン族／融合／効果 -> ドラゴン族/融合/効果）
        if "種族" in items:
            species_parts = [s.strip() for s in re.split(r"[／/]", items["種族"]) if s.strip()]
            ordered_arrows = "".join([d for d in CLOCKWISE_DIRS if d in parser.link_markers])
            formatted_species = []
            for sp in species_parts:
                if sp == "リンク" and ordered_arrows:
                    formatted_species.append(f"リンク（{ordered_arrows}）")
                else:
                    formatted_species.append(sp)
            parts.extend(formatted_species)

        if parts:
            meta_header = f"【{'/'.join(parts)}】"

        # 4. 攻撃力・守備力 / LINK数
        stat_parts = []
        if "攻撃力" in items:
            stat_parts.append(f"ATK:{items['攻撃力']}")
        if "リンク" in items and link_val:
            stat_parts.append(f"LINK-{link_val}")
        elif "守備力" in items:
            stat_parts.append(f"DEF:{items['守備力']}")
        stats_line = " ".join(stat_parts)

    # テキスト本文の組み立て（ペンデュラム対応）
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
    is_initial_db = len(existing_map) < 1000

    print("公式DBから最新カード一覧を取得中...")
    latest_basics = fetch_all_card_basics()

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

    merged_cards.sort(key=lambda x: int(x["id"]) if str(x["id"]).isdigit() else 0, reverse=True)
    print(f"全カード数: {len(merged_cards)}件 / 今回新規追加: {new_count}件")

    # meta（カード種別・ステータス行）が空、またはテキスト未取得のカードをすべて対象にする
    targets = [c for c in merged_cards if not c.get("meta") or "<br" in c.get("text", "").lower()]
    print(f"詳細フォーマット取得・再取得の残り枚数: {len(targets)}件")

    if targets:
        batch = targets[:MAX_DETAIL_FETCH_PER_RUN]
        print(f"今回のバッチで {len(batch)}件 の詳細データを取得します...")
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
