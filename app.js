(() => {
  const CARDS_JSON_URL = "./cards.json";
  const STORAGE_KEYS = {
    HISTORY: "ygo_wiki_history_v1",
    FAVORITES: "ygo_wiki_favorites_v1",
  };
  const MAX_HISTORY = 50;
  const MAX_SEARCH_RESULTS = 100;
  const LATEST_COUNT = 15;

  let allCards = [];
  let cardMap = new Map();
  let historyIds = [];
  let favoriteIds = [];
  let currentTab = "latest"; // "latest" | "history" | "favorites" | "search"
  let expandedCardIds = new Set();

  // DOM要素
  const headerDateEl = document.getElementById("header-update-date");
  const cardListEl = document.getElementById("card-list");
  const statusMsgEl = document.getElementById("status-message");
  const searchInputEl = document.getElementById("search-input");
  const searchClearBtn = document.getElementById("search-clear-btn");
  const tabButtons = document.querySelectorAll(".nav-tab-btn");

  // 初期化
  document.addEventListener("DOMContentLoaded", async () => {
    loadStorage();
    setupEventListeners();
    await loadCardsData();
  });

  function loadStorage() {
    try {
      const h = JSON.parse(localStorage.getItem(STORAGE_KEYS.HISTORY) || "[]");
      historyIds = Array.isArray(h) ? h.map(String) : [];
    } catch {
      historyIds = [];
    }

    try {
      const f = JSON.parse(localStorage.getItem(STORAGE_KEYS.FAVORITES) || "[]");
      favoriteIds = Array.isArray(f) ? f.map(String) : [];
    } catch {
      favoriteIds = [];
    }
  }

  function saveHistory() {
    localStorage.setItem(STORAGE_KEYS.HISTORY, JSON.stringify(historyIds));
  }

  function saveFavorites() {
    localStorage.setItem(STORAGE_KEYS.FAVORITES, JSON.stringify(favoriteIds));
  }

  function addToHistory(cardId) {
    const idStr = String(cardId);
    historyIds = [idStr, ...historyIds.filter((id) => id !== idStr)].slice(0, MAX_HISTORY);
    saveHistory();
  }

  function toggleFavorite(cardId) {
    const idStr = String(cardId);
    if (favoriteIds.includes(idStr)) {
      favoriteIds = favoriteIds.filter((id) => id !== idStr);
    } else {
      favoriteIds = [idStr, ...favoriteIds];
    }
    saveFavorites();
    renderCurrentView();
  }

  async function loadCardsData() {
    showStatus("カードデータを読み込み中...");
    try {
      // キャッシュ回避しつつ最新cards.jsonを取得
      const res = await fetch(`${CARDS_JSON_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      // 公式IDの降順（新しい順）にソート
      allCards = data.sort((a, b) => {
        const idA = parseInt(a.id, 10) || 0;
        const idB = parseInt(b.id, 10) || 0;
        return idB - idA;
      });

      cardMap.clear();
      let latestDate = "";
      for (const c of allCards) {
        c.id = String(c.id);
        cardMap.set(c.id, c);
        if (c.added_date && c.added_date > latestDate) {
          latestDate = c.added_date;
        }
      }

      if (headerDateEl) {
        headerDateEl.textContent = latestDate ? `${latestDate} 更新` : "2026/12/03 更新";
      }

      hideStatus();
      renderCurrentView();
    } catch (err) {
      console.error("cards.json 読み込み失敗:", err);
      showStatus("カードデータの読み込みに失敗しました。再読み込みしてください。");
    }
  }

  function setupEventListeners() {
    // タブ切り替え
    tabButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetTab = btn.dataset.tab;
        if (!targetTab) return;

        // 検索以外のタブを押したら検索欄をクリア
        if (searchInputEl && searchInputEl.value) {
          searchInputEl.value = "";
          updateSearchClearVisibility();
        }
        if (searchInputEl) searchInputEl.blur();

        currentTab = targetTab;
        updateActiveTabUI();
        renderCurrentView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });

    // 検索入力
    if (searchInputEl) {
      searchInputEl.addEventListener("input", () => {
        updateSearchClearVisibility();
        const q = searchInputEl.value.trim();
        if (q.length > 0) {
          currentTab = "search";
          updateActiveTabUI();
        } else if (currentTab === "search") {
          currentTab = "latest";
          updateActiveTabUI();
        }
        renderCurrentView();
      });

      searchInputEl.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          searchInputEl.blur();
        }
      });
    }

    // 検索クリアボタン
    if (searchClearBtn) {
      searchClearBtn.addEventListener("click", () => {
        if (!searchInputEl) return;
        searchInputEl.value = "";
        updateSearchClearVisibility();
        currentTab = "latest";
        updateActiveTabUI();
        renderCurrentView();
        searchInputEl.focus();
      });
    }
  }

  function updateSearchClearVisibility() {
    if (!searchClearBtn || !searchInputEl) return;
    if (searchInputEl.value.length > 0) {
      searchClearBtn.classList.remove("hidden");
    } else {
      searchClearBtn.classList.add("hidden");
    }
  }

  function updateActiveTabUI() {
    tabButtons.forEach((btn) => {
      if (btn.dataset.tab === currentTab) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    });
  }

  // あいまい検索用正規化（ひらがな→カタカナ、全角英数→半角英数、記号除去）
  function normalizeQuery(str) {
    if (!str) return "";
    return str
      .normalize("NFKC")
      .toLowerCase()
      .replace(/[\u3041-\u3096]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) + 0x60))
      .replace(/[\s・\-－―＝=：:「」『』（）()【】\[\]！!？?、。,.]/g, "");
  }

  function searchCards(query) {
    const normQ = normalizeQuery(query);
    if (!normQ) return [];

    const prefixMatches = [];
    const partialMatches = [];

    for (const card of allCards) {
      const normName = normalizeQuery(card.name);
      const normRuby = normalizeQuery(card.ruby);

      if (normName.startsWith(normQ) || normRuby.startsWith(normQ)) {
        prefixMatches.push(card);
      } else if (normName.includes(normQ) || normRuby.includes(normQ)) {
        partialMatches.push(card);
      }

      if (prefixMatches.length + partialMatches.length >= MAX_SEARCH_RESULTS * 2) {
        break;
      }
    }

    return [...prefixMatches, ...partialMatches].slice(0, MAX_SEARCH_RESULTS);
  }

  function renderCurrentView() {
    if (!cardListEl) return;

    let displayCards = [];
    let emptyText = "";

    if (currentTab === "search") {
      const q = searchInputEl ? searchInputEl.value.trim() : "";
      displayCards = searchCards(q);
      emptyText = `「${q}」に一致するカードが見つかりませんでした。`;
    } else if (currentTab === "history") {
      displayCards = historyIds.map((id) => cardMap.get(id)).filter(Boolean);
      emptyText = "閲覧履歴はまだありません。カード名を押してWikiを開くと履歴に残ります。";
    } else if (currentTab === "favorites") {
      displayCards = favoriteIds.map((id) => cardMap.get(id)).filter(Boolean);
      emptyText = "お気に入りはまだ登録されていません。右側の★ボタンで登録できます。";
    } else {
      displayCards = allCards.slice(0, LATEST_COUNT);
      emptyText = "カードデータがありません。";
    }

    if (displayCards.length === 0) {
      cardListEl.innerHTML = "";
      showStatus(emptyText);
      return;
    }

    hideStatus();
    const fragment = document.createDocumentFragment();
    displayCards.forEach((card) => {
      fragment.appendChild(createCardElement(card));
    });

    cardListEl.innerHTML = "";
    cardListEl.appendChild(fragment);
  }

  function createCardElement(card) {
    const isFav = favoriteIds.includes(card.id);
    const isExpanded = expandedCardIds.has(card.id);

    const itemEl = document.createElement("div");
    itemEl.className = `card-item${isExpanded ? " expanded" : ""}`;
    itemEl.dataset.id = card.id;

    // 上段行（左：カード名＆ルビ、右：詳細▼ボタン＆お気に入り★ボタン）
    const mainRow = document.createElement("div");
    mainRow.className = "card-main-row";

    // 左側：カード名・ルビエリア（タップでEUC-JPの遊戯王Wikiへジャンプ）
    const infoArea = document.createElement("div");
    infoArea.className = "card-info-area";
    infoArea.innerHTML = `
      <div class="card-title">《${escapeHtml(card.name)}》</div>
      <div class="card-ruby">${escapeHtml(card.ruby || "")}</div>
    `;
    infoArea.addEventListener("click", () => {
      if (searchInputEl) searchInputEl.blur();
      addToHistory(card.id);
      openYugiohWiki(card.name);
    });

    // 右側：アクションボタン群（▼ + ★）
    const actionsArea = document.createElement("div");
    actionsArea.className = "card-actions-area";

    // 逆三角（▼）詳細開閉ボタン（★の左側に配置）
    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = `card-action-btn expand-btn${isExpanded ? " active" : ""}`;
    expandBtn.setAttribute("aria-label", "カードテキストを表示");
    expandBtn.textContent = isExpanded ? "▲" : "▼";
    expandBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      // キーボードが開いていれば自動で閉じる
      if (document.activeElement && typeof document.activeElement.blur === "function") {
        document.activeElement.blur();
      }
      if (searchInputEl) searchInputEl.blur();

      if (expandedCardIds.has(card.id)) {
        expandedCardIds.delete(card.id);
        itemEl.classList.remove("expanded");
        expandBtn.classList.remove("active");
        expandBtn.textContent = "▼";
        detailPanel.classList.add("hidden");
      } else {
        expandedCardIds.add(card.id);
        itemEl.classList.add("expanded");
        expandBtn.classList.add("active");
        expandBtn.textContent = "▲";
        detailPanel.classList.remove("hidden");
      }
    });

    // お気に入り★ボタン
    const favBtn = document.createElement("button");
    favBtn.type = "button";
    favBtn.className = `card-action-btn fav-btn${isFav ? " active" : ""}`;
    favBtn.setAttribute("aria-label", "お気に入り登録");
    favBtn.textContent = "★";
    favBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleFavorite(card.id);
    });

    actionsArea.appendChild(expandBtn);
    actionsArea.appendChild(favBtn);

    mainRow.appendChild(infoArea);
    mainRow.appendChild(actionsArea);
    itemEl.appendChild(mainRow);

    // 下段：アコーディオン詳細パネル
    const detailPanel = document.createElement("div");
    detailPanel.className = `card-detail-panel${isExpanded ? "" : " hidden"}`;
    detailPanel.innerHTML = buildDetailPanelHTML(card);
    itemEl.appendChild(detailPanel);

    return itemEl;
  }

  // <br> や &lt;br&gt; を確実に改行コード(\n)に変換する
  function formatDetailLineBreaks(raw) {
    if (!raw) return "";
    return String(raw)
      .replace(/&lt;br\s*\/?&gt;/gi, "\n")
      .replace(/<br\s*\/?>/gi, "\n")
      .replace(/\r\n/g, "\n")
      .trim();
  }

  function buildDetailPanelHTML(card) {
    const metaText = formatDetailLineBreaks(card.meta);
    const bodyText = formatDetailLineBreaks(card.text);
    const statsText = formatDetailLineBreaks(card.stats);

    let htmlParts = [];

    if (metaText) {
      htmlParts.push(`<div class="card-detail-meta">${escapeHtml(metaText)}</div>`);
    }
    if (bodyText) {
      htmlParts.push(`<div class="card-detail-body">${escapeHtml(bodyText)}</div>`);
    }
    if (statsText) {
      htmlParts.push(`<div class="card-detail-stats">${escapeHtml(statsText)}</div>`);
    }

    if (htmlParts.length === 0) {
      return `<div class="card-detail-empty">テキストデータ未取得のカードです（カード名タップでWikiを開けます）</div>`;
    }

    return htmlParts.join("");
  }

  // 遊戯王カードWiki（EUC-JP URLエンコード）を開く
  function openYugiohWiki(cardName) {
    const pageTitle = `《${cardName}》`;
    let encoded = "";

    if (typeof Encoding !== "undefined") {
      const unicodeArray = Encoding.stringToCode(pageTitle);
      const eucjpArray = Encoding.convert(unicodeArray, {
        to: "EUCJP",
        from: "UNICODE",
      });
      encoded = Encoding.urlEncode(eucjpArray);
    } else {
      encoded = encodeURIComponent(pageTitle);
    }

    const wikiUrl = `https://yugioh-wiki.net/index.php?${encoded}`;
    window.open(wikiUrl, "_blank", "noopener");
  }

  function showStatus(msg) {
    if (!statusMsgEl) return;
    statusMsgEl.textContent = msg;
    statusMsgEl.classList.remove("hidden");
  }

  function hideStatus() {
    if (!statusMsgEl) return;
    statusMsgEl.classList.add("hidden");
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
})();
