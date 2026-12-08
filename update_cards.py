import html
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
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


def http_get_text(opener, url, params=None, timeout=12):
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


class CardListHTMLParser(HTMLParser):
    TARGET_CLASSES = {
        "card_name",
        "card_ruby",
        "box_card_attribute",
        "box_card_level_rank",
        "box_card_linkmarker",
        "card_info_species_and_other_item",
        "atk_power",
        "def_power",
        "box_card_effect",
        "box_card_pen_scale",
        "box_card_pen_effect",
        "box_card_text",
    }

    def __init__(self):
        super().__init__()
        self.cards = []
        self.in_row = False
        self.row_div_depth = 0
        self.current_card = None

        self.active_field = None
        self.field_tag_depth = 0
        self.tag_depth = 0
        self.buf = []

    def _start_new_card(self):
        self.current_card = {
            "id": "",
            "fields": {},
            "link_markers": set(),
        }

    def _finish_card(self):
        if self.current_card and self.current_card["id"] and self.current_card["fields"].get("card_name"):
            self.cards.append(self.current_card)
        self.current_card = None

    def handle_starttag(self, tag, attrs):
        self.tag_depth += 1
        attr_dict = dict(attrs)
        cls_str = attr_dict.get("class", "")
        classes = set(cls_str.split())

        if tag == "div" and "t_row" in classes:
            if self.in_row:
                self._finish_card()
            self.in_row = True
            self.row_div_depth = self.tag_depth
            self._start_new_card()

        if not self.in_row or not self.current_card:
            return

        if not self.current_card["id"]:
            val_or_href = attr_dict.get("value", "") + " " + attr_dict.get("href", "")
            m = re.search(r"cid=(\d+)", val_or_href)
            if m:
                self.current_card["id"] = m.group(1)

        marker_str = cls_str + " " + attr_dict.get("src", "")
        if "link_marker" in marker_str:
            for m in re.finditer(r"link_marker[_-]?(\d)", marker_str):
                if m.group(1) in LINK_DIR_MAP:
                    self.current_card["link_markers"].add(LINK_DIR_MAP[m.group(1)])

        if self.active_field is None:
            matched = classes & self.TARGET_CLASSES
            if matched:
                self.active_field = next(iter(matched))
                self.field_tag_depth = self.tag_depth
                self.buf = []
        elif tag == "br":
            self.buf.append("\n")

    def handle_endtag(self, tag):
        if self.active_field is not None and self.tag_depth == self.field_tag_depth:
            raw_text = html.unescape("".join(self.buf))
            lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in raw_text.split("\n")]
            cleaned = "\n".join([line for line in lines if line])
            if cleaned:
                self.current_card["fields"][self.active_field] = cleaned
            self.active_field = None
            self.buf = []

        if self.in_row and tag == "div" and self.tag_depth == self.row_div_depth:
            self._finish_card()
            self.in_row = False

        self.tag_depth -= 1

    def handle_data(self, data):
        if self.active_field is not None:
            self.buf.append(data)


def format_parsed_card(raw_card):
    cid = raw_card["id"]
    f = raw_card["fields"]
    link_markers = raw_card["link_markers"]

    name = re.sub(r"\s+", " ", f.get("card_name", "")).strip()
    ruby = re.sub(r"\s+", " ", f.get("card_ruby", "")).strip()
    if not name:
        return None

    attr_val = f.get("box_card_attribute", "")
    level_rank_val = f.get("box_card_level_rank", "")
    link_val_raw = f.get("box_card_linkmarker", "")
    species_val = f.get("card_info_species_and_other_item", "")
    atk_val = f.get("atk_power", "")
    def_val = f.get("def_power", "")
    effect_type_val = f.get("box_card_effect", "")
    scale_val_raw = f.get("box_card_pen_scale", "")
    pen_effect_text = f.get("box_card_pen_effect", "")
    card_text = f.get("box_card_text", "")

    meta_header = ""
    stats_line = ""

    if not attr_val and not species_val:
        clean_eff = re.sub(r"\s+", "", effect_type_val)
        meta_header = f"【{clean_eff}】" if clean_eff else "【魔法・罠】"
    else:
        parts = []
        link_num = ""
        if link_val_raw:
            link_num = re.sub(r"[^0-9]", "", link_val_raw)
            if link_num:
                parts.append(link_num)
        elif level_rank_val:
            lr_num = re.sub(r"[^0-9]", "", level_rank_val)
            if lr_num:
                parts.append(lr_num)

        if attr_val:
            parts.append(re.sub(r"属性$", "", attr_val).strip())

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
    log("初期セッション確立中...")
    try:
        http_get_text(opener, BASE_URL, params={"request_locale": "ja"}, timeout=12)
        log("初期セッション確立成功")
    except Exception as e:
        log(f"初期セッション確立エラー: {e}")
        return {}

    cards = {}
    page = 1
    rp = 100
    max_pages_guard = 200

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
            html_text = http_get_text(opener, BASE_URL, params=params, timeout=12)
        except Exception as e:
            log(f"一覧取得エラー (page={page}): {e}")
            break

        parser = CardListHTMLParser()
        parser.feed(html_text)

        if not parser.cards:
            log(f"page {page}: カード行が見つからないため終了します（HTML長: {len(html_text)}）。")
            break

        prev_total = len(cards)
        for raw_c in parser.cards:
            formatted = format_parsed_card(raw_c)
            if formatted:
                cards[formatted["id"]] = formatted

        newly_added = len(cards) - prev_total
        log(f"取得 page {page}: ページ内{len(parser.cards)}件 / 新規{newly_added}件 (累計 {len(cards)}件)")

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
