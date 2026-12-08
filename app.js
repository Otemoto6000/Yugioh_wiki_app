// 状態管理
let allCards = [];
let currentTab = "latest"; // "latest" | "history" | "favorites" | "search"
let isEditing = false;

// ローカル保存データ（履歴・お気に入り・詳細テキストキャッシュ）
let historyList = JSON.parse(localStorage.getItem("yg_wiki_history") || "[]");
let favoriteList = JSON.parse(localStorage.getItem("yg_wiki_favorites") || "[]");
let detailCache = JSON.parse(localStorage.getItem("yg_wiki_detail_cache_v2") || "{}");

// DOM要素
const mainContent = document.getElementById("main-content");
const pageTitle = document.getElementById("page-title");
const editBtn = document.getElementById("edit-btn");
const statusMessage = document.getElementById("status-message");
const searchExtras = document.getElementById("search-extras");
const directWikiBtn = document.getElementById("direct-wiki-btn");
const directWikiText = document.getElementById("direct-wiki-text");
const cardListEl = document.getElementById("card-list");
const bottomNav = document.getElementById("bottom-nav");
const searchBarContainer = document.getElementById("search-bar-container");
const searchInput = document.getElementById("search-input");
const clearInputBtn = document.getElementById("clear-input-btn");
const openSearchBtn = document.getElementById("open-search-btn");
const confirmSearchBtn = document.getElementById("confirm-search-btn");
const searchHomeBtn = document.getElementById("search-home-btn");
const navItems = document.querySelectorAll(".nav-item");

// iOS Safari/PWAのキーボード出現時に検索バーをキーボードのすぐ上に固定する処理
function updateSearchBarPosition() {
  if (window.visualViewport) {
    const vv = window.visualViewport;
    const keyboardHeight = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
    if (keyboardHeight > 50) {
      searchBarContainer.style.bottom = `${keyboardHeight + 8}px`;
    } else {
      searchBarContainer.style.bottom = "";
    }
  }
}

if (window.visualViewport) {
  window.visualViewport.addEventListener("resize", updateSearchBarPosition);
  window.visualViewport.addEventListener("scroll", updateSearchBarPosition);
}

// 文字列の正規化（ひらがな→カタカナ、全角英数→半角、小文字化）
function normalizeText(str) {
  if (!str) return "";
  return str
    .replace(/[\u3041-\u3096]/g, ch => String.fromCharCode(ch.charCodeAt(0) + 0x60))
    .replace(/[Ａ-Ｚａ-ｚ０-９]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0))
    .replace(/[～〜\-－‐―]/g, "")
    .replace(/[\s・･：:！!？?「」『』《》]/g, "")
    .toLowerCase();
}

// 文字列を遊戯王Wiki用のEUC-JPパーセントエンコードに変換する関数
function encodeToWikiEucJp(str) {
  if (typeof Encoding === "undefined") {
    return encodeURIComponent(str);
  }
  const unicodeArray = Encoding.stringToCode(str);
  const eucjpArray = Encoding.convert(unicodeArray, {
    to: "EUCJP",
    from: "UNICODE"
  });
  return Encoding.urlEncode(eucjpArray);
}

// 遊戯王Wikiの個別カードページへ直接ジャンプする
function openYugiohWiki(cardName) {
  addToHistory(cardName);

  const wikiPageTitle = `《${cardName}》`;
  const encodedTitle = encodeToWikiEucJp(wikiPageTitle);
  const wikiUrl = `https://yugioh-wiki.net/index.php?${encodedTitle}`;

  window.open(wikiUrl, "_blank", "noopener,noreferrer");
}

// 上部の「〇〇 でWiki検索」ボタン用
function searchYugiohWiki(query) {
  const encodedQuery = encodeToWikiEucJp(query);
  const wikiSearchUrl = `https://yugioh-wiki.net/index.php?cmd=search&word=${encodedQuery}&type=AND`;

  window.open(wikiSearchUrl, "_blank", "noopener,noreferrer");
}

// 履歴に追加（最大50件）
function addToHistory(cardName) {
  const cardObj = allCards.find(c => c.name === cardName) || { id: "", name: cardName, ruby: "" };
  historyList = [cardObj, ...historyList.filter(item => item.name !== cardName)].slice(0, 50);
  localStorage.setItem("yg_wiki_history", JSON.stringify(historyList));
  if (currentTab === "history") renderList();
}

// お気に入りの切り替え
function toggleFavorite(cardObj, event) {
  event.stopPropagation();
  const exists = favoriteList.some(item => item.name === cardObj.name);
  if (exists) {
    favoriteList = favoriteList.filter(item => item.name !== cardObj.name);
  } else {
    favoriteList = [cardObj, ...favoriteList];
  }
  localStorage.setItem("yg_wiki_favorites", JSON.stringify(favoriteList));
  renderList();
}

// 履歴・お気に入りから個別削除
function removeFromCurrentList(cardName, event) {
  event.stopPropagation();
  if (currentTab === "history") {
    historyList = historyList.filter(item => item.name !== cardName);
    localStorage.setItem("yg_wiki_history", JSON.stringify(historyList));
  } else if (currentTab === "favorites") {
    favoriteList = favoriteList.filter(item => item.name !== cardName);
    localStorage.setItem("yg_wiki_favorites", JSON.stringify(favoriteList));
  }
  renderList();
}

// 一番新しいカードの日付（yyyy/mm/dd 更新）を取得するヘルパー
function getLatestDateTitle(sortedCards) {
  if (!sortedCards || sortedCards.length === 0) {
    return "最新の15件";
  }
  // カードデータ内に release_date ("2026/12/08" や "2026-12-08") があればそれを使用
  for (let i = 0; i < Math.min(sortedCards.length, 15); i++) {
    const rawDate = sortedCards[i].release_date || sortedCards[i].date;
    if (rawDate) {
      const normalized = String(rawDate).replace(/-/g, "/");
      const match = normalized.match(/(\d{4})\/(\d{1,2})\/(\d{1,2})/);
      if (match) {
        const y = match[1];
        const m = match[2].padStart(2, "0");
        const d = match[3].padStart(2, "0");
        return `${y}/${m}/${d} 更新`;
      }
    }
  }
  // まだ日付データが付与される前の場合は今日の日付を表示
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}/${m}/${d} 更新`;
}

// 公式DBのHTMLから【レベル/属性/種族/種類】・テキスト・ATK/DEFを抽出する関数
function parseOfficialCardHtml(htmlText) {
  const parser = new DOMParser();
  const doc = parser.parseFromString(htmlText, "text/html");

  const items = {};
  doc.querySelectorAll(".item_box").forEach(box => {
    const titleEl = box.querySelector(".item_box_title");
    const valueEl = box.querySelector(".item_box_value");
    if (titleEl && valueEl) {
      const key = titleEl.textContent.trim();
      const val = valueEl.textContent.replace(/\s+/g, " ").trim();
      items[key] = val;
    }
  });

  let cardText = "";
  let pendulumText = "";
  doc.querySelectorAll(".item_box_text").forEach(box => {
    const titleEl = box.querySelector(".text_title");
    const titleStr = titleEl ? titleEl.textContent.trim() : "";
    const clone = box.cloneNode(true);
    const tInClone = clone.querySelector(".text_title");
    if (tInClone) tInClone.remove();

    clone.querySelectorAll("br").forEach(br => br.replaceWith("\n"));
    const bodyStr = clone.textContent
      .split("\n")
      .map(line => line.trim())
      .filter(line => line.length > 0)
      .join("\n");

    if (titleStr.includes("ペンデュラム")) {
      pendulumText = bodyStr;
    } else if (titleStr.includes("テキスト")) {
      cardText = bodyStr;
    }
  });

  let metaHeader = "";
  let statsLine = "";

  if (items["効果"] && !items["属性"]) {
    metaHeader = `【${items["効果"]}】`;
  } else if (items["属性"] || items["種族"]) {
    const parts = [];

    if (items["レベル"]) {
      parts.push(items["レベル"].replace(/[^0-9]/g, "") || items["レベル"]);
    } else if (items["ランク"]) {
      parts.push(`ランク${items["ランク"].replace(/[^0-9]/g, "") || items["ランク"]}`);
    } else if (items["リンク"]) {
      parts.push(`LINK-${items["リンク"].replace(/[^0-9]/g, "") || items["リンク"]}`);
    }

    if (items["ペンデュラムスケール"]) {
      const scaleNum = items["ペンデュラムスケール"].replace(/[^0-9]/g, "") || items["ペンデュラムスケール"];
      parts.push(`P${scaleNum}`);
    }

    if (items["属性"]) {
      parts.push(items["属性"].replace(/属性$/, ""));
    }

    if (items["種族"]) {
      const speciesParts = items["種族"]
        .split(/[／/]/)
        .map(s => s.trim())
        .filter(Boolean);
      parts.push(...speciesParts);
    }

    if (parts.length > 0) {
      metaHeader = `【${parts.join("/")}】`;
    }

    const statParts = [];
    if (items["攻撃力"]) {
      statParts.push(`ATK:${items["攻撃力"]}`);
    }
    if (items["守備力"]) {
      statParts.push(`DEF:${items["守備力"]}`);
    }
    statsLine = statParts.join(" ");
  }

  let fullText = cardText;
  if (pendulumText) {
    fullText = `【P効果】\n${pendulumText}\n\n【モンスター効果】\n${cardText}`;
  }

  if (!metaHeader && !fullText) {
    return null;
  }

  return {
    meta: metaHeader,
    stats: statsLine,
    text: fullText
  };
}

// 詳細データを取得する（cards.json内蔵データ最優先 → キャッシュ → 公式DB取得）
async function fetchCardDetail(cardObj) {
  // 1. cards.json 内にあらかじめテキストデータが入っている場合は通信ゼロで即座に表示
  if (cardObj.meta || cardObj.text) {
    return {
      meta: cardObj.meta || "",
      stats: cardObj.stats || "",
      text: cardObj.text || ""
    };
  }

  // 2. スマホ内キャッシュにあれば即座に表示
  const cacheKey = cardObj.id || cardObj.name;
  if (detailCache[cacheKey]) {
    return detailCache[cacheKey];
  }

  if (!cardObj.id) {
    throw new Error("カードIDが見つかりません");
  }

  // 3. まだデータがない場合のみ公式DBから取得してキャッシュ保存
  const targetUrl = `https://www.db.yugioh-card.com/yugiohdb/card_search.action?ope=2&cid=${encodeURIComponent(cardObj.id)}&request_locale=ja`;
  const proxyUrls = [
    `https://api.allorigins.win/raw?url=${encodeURIComponent(targetUrl)}`,
    `https://corsproxy.io/?${encodeURIComponent(targetUrl)}`
  ];

  for (const url of proxyUrls) {
    try {
      const res = await fetch(url);
      if (!res.ok) continue;
      const html = await res.text();
      const parsed = parseOfficialCardHtml(html);
      if (parsed) {
        detailCache[cacheKey] = parsed;
        try {
          localStorage.setItem("yg_wiki_detail_cache_v2", JSON.stringify(detailCache));
        } catch (e) {}
        return parsed;
      }
    } catch (e) {
      // 次のプロキシを試す
    }
  }

  throw new Error("詳細テキストを取得できませんでした");
}

// 詳細バナーの描画ヘルパー
function renderDetailContent(bannerEl, detail) {
  bannerEl.innerHTML = "";
  if (detail.meta) {
    const metaDiv = document.createElement("div");
    metaDiv.className = "detail-meta";
    metaDiv.textContent = detail.meta;
    bannerEl.appendChild(metaDiv);
  }
  if (detail.text) {
    const textDiv = document.createElement("div");
    textDiv.className = "detail-text";
    textDiv.textContent = detail.text;
    bannerEl.appendChild(textDiv);
  }
  if (detail.stats) {
    const statsDiv = document.createElement("div");
    statsDiv.className = "detail-stats";
    statsDiv.style.marginTop = "6px";
    statsDiv.style.marginBottom = "0";
    statsDiv.textContent = detail.stats;
    bannerEl.appendChild(statsDiv);
  }
}

// 「詳細表示」ボタンの開閉処理
async function toggleCardDetail(cardObj, detailBtn, detailBanner, event) {
  event.stopPropagation();

  // キーボードが開いている場合はスッと閉じる
  if (document.activeElement === searchInput) {
    searchInput.blur();
    updateSearchBarPosition();
  }

  const isOpen = !detailBanner.classList.contains("hidden");
  if (isOpen) {
    detailBanner.classList.add("hidden");
    detailBtn.classList.remove("active");
    detailBtn.textContent = "詳細表示";
    return;
  }

  detailBanner.classList.remove("hidden");
  detailBtn.classList.add("active");
  detailBtn.textContent = "閉じる";

  if (detailBanner.dataset.loaded === "true") {
    return;
  }

  // cards.json に既にテキストが入っている場合はローディング表示なしで即描画
  if (cardObj.meta || cardObj.text) {
    detailBanner.dataset.loaded = "true";
    renderDetailContent(detailBanner, {
      meta: cardObj.meta || "",
      stats: cardObj.stats || "",
      text: cardObj.text || ""
    });
    return;
  }

  detailBanner.innerHTML = `<div class="detail-loading">カード情報を読み込み中...</div>`;

  try {
    const detail = await fetchCardDetail(cardObj);
    detailBanner.dataset.loaded = "true";
    renderDetailContent(detailBanner, detail);
  } catch (err) {
    detailBanner.innerHTML = `<div class="detail-loading">詳細を取得できませんでした（タップしてWikiで確認してください）</div>`;
  }
}

// カードリストの描画
function renderList() {
  cardListEl.innerHTML = "";
  let targetCards = [];

  if (currentTab === "latest") {
    editBtn.classList.add("hidden");
    searchExtras.classList.add("hidden");
    const sorted = [...allCards].sort((a, b) => (Number(b.id) || 0) - (Number(a.id) || 0));
    pageTitle.textContent = getLatestDateTitle(sorted);
    targetCards = sorted.slice(0, 15);
  } else if (currentTab === "history") {
    pageTitle.textContent = "履歴";
    editBtn.classList.remove("hidden");
    searchExtras.classList.add("hidden");
    targetCards = historyList;
  } else if (currentTab === "favorites") {
    pageTitle.textContent = "お気に入り";
    editBtn.classList.remove("hidden");
    searchExtras.classList.add("hidden");
    targetCards = favoriteList;
  } else if (currentTab === "search") {
    pageTitle.textContent = "検索結果";
    editBtn.classList.add("hidden");
    const rawQuery = searchInput.value.trim();

    if (!rawQuery) {
      searchExtras.classList.add("hidden");
      statusMessage.textContent = "カード名を入力してください";
      statusMessage.classList.remove("hidden");
      return;
    }

    searchExtras.classList.remove("hidden");
    directWikiText.textContent = `${rawQuery} でWiki検索`;

    const normQuery = normalizeText(rawQuery);
    const prefixMatches = [];
    const partialMatches = [];

    for (let i = 0; i < allCards.length; i++) {
      const c = allCards[i];
      if (c._normName.startsWith(normQuery) || c._normRuby.startsWith(normQuery)) {
        prefixMatches.push(c);
      } else if (c._normName.includes(normQuery) || c._normRuby.includes(normQuery)) {
        partialMatches.push(c);
      }
      if (prefixMatches.length + partialMatches.length >= 80) break;
    }

    targetCards = [...prefixMatches, ...partialMatches].slice(0, 60);
  }

  if (targetCards.length === 0) {
    statusMessage.textContent = currentTab === "search" ? "一致するカードが見つかりません" : "データがありません";
    statusMessage.classList.remove("hidden");
    return;
  }

  statusMessage.classList.add("hidden");

  const fragment = document.createDocumentFragment();
  targetCards.forEach(card => {
    const li = document.createElement("li");
    li.className = "card-item";

    const mainRow = document.createElement("div");
    mainRow.className = "card-main-row";
    mainRow.onclick = () => openYugiohWiki(card.name);

    const infoDiv = document.createElement("div");
    infoDiv.className = "card-info";

    const titleDiv = document.createElement("div");
    titleDiv.className = "card-title";
    titleDiv.textContent = `《${card.name}》`;
    infoDiv.appendChild(titleDiv);

    if (card.ruby) {
      const rubyDiv = document.createElement("div");
      rubyDiv.className = "card-ruby";
      rubyDiv.textContent = card.ruby;
      infoDiv.appendChild(rubyDiv);
    }

    mainRow.appendChild(infoDiv);

    const detailBanner = document.createElement("div");
    detailBanner.className = "card-detail-banner hidden";

    const actionsDiv = document.createElement("div");
    actionsDiv.className = "card-actions";

    if (isEditing && (currentTab === "history" || currentTab === "favorites")) {
      const delBtn = document.createElement("button");
      delBtn.className = "delete-btn";
      delBtn.textContent = "削除";
      delBtn.onclick = (e) => removeFromCurrentList(card.name, e);
      actionsDiv.appendChild(delBtn);
    } else {
      const detailBtn = document.createElement("button");
      detailBtn.className = "detail-btn";
      detailBtn.textContent = "詳細表示";
      detailBtn.onclick = (e) => toggleCardDetail(card, detailBtn, detailBanner, e);
      actionsDiv.appendChild(detailBtn);

      const isFav = favoriteList.some(f => f.name === card.name);
      const starBtn = document.createElement("button");
      starBtn.className = `star-btn ${isFav ? "active" : ""}`;
      starBtn.innerHTML = `<svg viewBox="0 0 24 24"><polygon points="12,2 15.09,8.26 22,9.27 17,14.14 18.18,21.02 12,17.77 5.82,21.02 7,14.14 2,9.27 8.91,8.26"/></svg>`;
      starBtn.onclick = (e) => toggleFavorite(card, e);
      actionsDiv.appendChild(starBtn);
    }

    mainRow.appendChild(actionsDiv);
    li.appendChild(mainRow);
    li.appendChild(detailBanner);

    fragment.appendChild(li);
  });

  cardListEl.appendChild(fragment);
}

// タブ切り替えイベント
navItems.forEach(btn => {
  btn.addEventListener("click", () => {
    navItems.forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    currentTab = btn.dataset.tab;
    isEditing = false;
    editBtn.classList.remove("editing");
    editBtn.textContent = "編集";
    mainContent.scrollTop = 0;
    renderList();
  });
});

// 編集ボタン
editBtn.addEventListener("click", () => {
  isEditing = !isEditing;
  editBtn.classList.toggle("editing", isEditing);
  editBtn.textContent = isEditing ? "完了" : "編集";
  renderList();
});

// 検索モードを開く
openSearchBtn.addEventListener("click", () => {
  currentTab = "search";
  isEditing = false;
  bottomNav.classList.add("hidden");
  searchBarContainer.classList.remove("hidden");
  searchInput.focus();
  updateSearchBarPosition();
  renderList();
});

// 右側のチェックボタン
confirmSearchBtn.addEventListener("click", () => {
  searchInput.blur();
  updateSearchBarPosition();
});

// 検索バー左側のホームボタン
searchHomeBtn.addEventListener("click", () => {
  searchInput.blur();
  searchBarContainer.classList.add("hidden");
  bottomNav.classList.remove("hidden");
  navItems.forEach(b => b.classList.toggle("active", b.dataset.tab === "latest"));
  currentTab = "latest";
  mainContent.scrollTop = 0;
  renderList();
});

// 検索入力イベント
searchInput.addEventListener("input", () => {
  clearInputBtn.classList.toggle("hidden", searchInput.value.length === 0);
  mainContent.scrollTop = 0;
  renderList();
});

// クリアボタン
clearInputBtn.addEventListener("click", () => {
  searchInput.value = "";
  clearInputBtn.classList.add("hidden");
  searchInput.focus();
  mainContent.scrollTop = 0;
  renderList();
});

// 「〇〇でWiki検索」ボタン
directWikiBtn.addEventListener("click", () => {
  const q = searchInput.value.trim();
  if (q) searchYugiohWiki(q);
});

// 初期データ読み込み
async function init() {
  const cached = localStorage.getItem("yg_wiki_cards_cache");
  if (cached) {
    try {
      allCards = JSON.parse(cached);
      prepareSearchIndex();
      renderList();
    } catch (e) {}
  }

  try {
    const res = await fetch(`./cards.json?t=${Date.now()}`);
    if (!res.ok) throw new Error("JSON fetch failed");
    const freshCards = await res.json();
    if (Array.isArray(freshCards) && freshCards.length > 0) {
      allCards = freshCards;
      localStorage.setItem("yg_wiki_cards_cache", JSON.stringify(freshCards));
      prepareSearchIndex();
      renderList();
    }
  } catch (err) {
    if (allCards.length === 0) {
      statusMessage.textContent = "カードデータの読み込みに失敗しました。再読み込みしてください。";
    }
  }
}

function prepareSearchIndex() {
  for (let i = 0; i < allCards.length; i++) {
    allCards[i]._normName = normalizeText(allCards[i].name);
    allCards[i]._normRuby = normalizeText(allCards[i].ruby);
  }
}

init();
