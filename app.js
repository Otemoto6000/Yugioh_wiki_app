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
  let userIsTouching = false;
  let suppressAutoScrollUntil = 0;
  let pinRafId = null;

  // DOM要素
  const headerEl = document.querySelector(".app-header");
  const headerDateEl = document.getElementById("header-update-date");
  const mainContentEl = document.querySelector(".main-content") || document.querySelector(".app-main");
  const cardListEl = document.getElementById("card-list");
  const statusMsgEl = document.getElementById("status-message");

  const bottomFloatingWrap = document.querySelector(".bottom-floating-wrap");
  const floatingNavRow = document.getElementById("floating-nav-row");
  const searchBarOverlay = document.getElementById("search-bar-overlay");
  const searchOpenBtn = document.getElementById("search-open-btn");
  const searchCloseBtn = document.getElementById("search-close-btn");
  const searchInputEl = document.getElementById("search-input");
  const searchClearBtn = document.getElementById("search-clear-btn");
  const tabButtons = document.querySelectorAll(".nav-tab-btn");

  document.addEventListener("DOMContentLoaded", async () => {
    loadStorage();
    setupEventListeners();
    setupViewportPinning();
    await loadCardsData();
  });

  // PWA前提：bodyはロックせず、.main-contentの高さだけをキーボード上端にピタッと合わせる
  function updateFloatingBarPosition() {
    if (!bottomFloatingWrap) return;
    const vv = window.visualViewport;
    const isSearchOpen = searchBarOverlay && !searchBarOverlay.classList.contains("hidden");

    if (!vv || !isSearchOpen) {
      document.body.classList.remove("keyboard-open");
      bottomFloatingWrap.style.transform = "";
      if (mainContentEl) {
        mainContentEl.style.height = "";
      }
      stopPinLoop();
      return;
    }

    const screenHeight = window.innerHeight;
    const isKeyboardVisible = (screenHeight - vv.height) > 100 || document.activeElement === searchInputEl;

    if (isKeyboardVisible) {
      document.body.classList.add("keyboard-open");
      const barHeight = bottomFloatingWrap.offsetHeight || 54;
      const targetY = Math.max(8, vv.offsetTop + vv.height - barHeight - 8);
      bottomFloatingWrap.style.transform = `translate3d(0, ${Math.round(targetY)}px, 0)`;

      if (mainContentEl) {
        const headerHeight = headerEl ? headerEl.offsetHeight : 0;
        const availableHeight = Math.max(120, Math.round(vv.height - headerHeight));
        mainContentEl.style.height = `${availableHeight}px`;
      }
    } else {
      document.body.classList.remove("keyboard-open");
      bottomFloatingWrap.style.transform = "";
      if (mainContentEl) {
        mainContentEl.style.height = "";
      }
    }
  }

  function startPinLoop() {
    if (pinRafId !== null) return;
    const tick = () => {
      const isSearchOpen = searchBarOverlay && !searchBarOverlay.classList.contains("hidden");
      if (!isSearchOpen) {
        pinRafId = null;
        return;
      }
      updateFloatingBarPosition();
      pinRafId = requestAnimationFrame(tick);
    };
    pinRafId = requestAnimationFrame(tick);
  }

  function stopPinLoop() {
    if (pinRafId !== null) {
      cancelAnimationFrame(pinRafId);
      pinRafId = null;
    }
  }

  function resetFocusJumpIfNeeded() {
    if (userIsTouching) return;
    if (Date.now() > suppressAutoScrollUntil) return;
    if (window.scrollY !== 0) {
      window.scrollTo(0, 0);
    }
  }

  function setupViewportPinning() {
    window.addEventListener("touchstart", () => {
      userIsTouching = true;
      suppressAutoScrollUntil = 0;
      updateFloatingBarPosition();
    }, { passive: true });

    window.addEventListener("touchmove", () => {
      updateFloatingBarPosition();
    }, { passive: true });

    window.addEventListener("touchend", () => {
      userIsTouching = false;
      updateFloatingBarPosition();
    }, { passive: true });

    window.addEventListener("touchcancel", () => {
      userIsTouching = false;
      updateFloatingBarPosition();
    }, { passive: true });

    if (!window.visualViewport) return;
    window.visualViewport.addEventListener("resize", () => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    });
    window.visualViewport.addEventListener("scroll", () => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    });
    window.addEventListener("scroll", () => {
      if (document.body.classList.contains("keyboard-open")) {
        resetFocusJumpIfNeeded();
        updateFloatingBarPosition();
      }
    }, { passive: true });
    window.addEventListener("resize", updateFloatingBarPosition);
  }

  function scrollListToTop() {
    if (mainContentEl) {
      mainContentEl.scrollTop = 0;
    }
    window.scrollTo(0, 0);
  }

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
      const res = await fetch(`${CARDS_JSON_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      allCards = data.sort((a, b) => {
        const idA = parseInt(a.id, 10) || 0;
        const idB = parseInt(b.id, 10) || 0;
        return idB - idA;
      });

      cardMap.clear();
      let latestDate = "";
      for (const c of allCards) {
        c.id = String(c.id);
        c._normName = normalizeQuery(c.name);
        c._normRuby = normalizeQuery(c.ruby);
        c._normText = normalizeQuery(c.text);
        c._rawTextLower = (c.text || "").normalize("NFKC").toLowerCase();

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

  function openSearchBar() {
    suppressAutoScrollUntil = Date.now() + 550;
    scrollListToTop();

    if (floatingNavRow) floatingNavRow.classList.add("hidden");
    if (searchBarOverlay) searchBarOverlay.classList.remove("hidden");
    startPinLoop();

    if (searchInputEl) {
      searchInputEl.focus({ preventScroll: true });
      if (searchInputEl.value.trim().length > 0) {
        currentTab = "search";
        renderCurrentView();
      }
    }
    updateFloatingBarPosition();
    requestAnimationFrame(() => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    });
    setTimeout(() => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    }, 80);
    setTimeout(() => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    }, 250);
    setTimeout(() => {
      resetFocusJumpIfNeeded();
      updateFloatingBarPosition();
    }, 450);
  }

  function closeSearchBar() {
    suppressAutoScrollUntil = 0;
    stopPinLoop();
    if (searchInputEl) {
      searchInputEl.value = "";
      searchInputEl.blur();
    }
    updateSearchClearVisibility();
    if (searchBarOverlay) searchBarOverlay.classList.add("hidden");
    if (floatingNavRow) floatingNavRow.classList.remove("hidden");
    document.body.classList.remove("keyboard-open");
    if (bottomFloatingWrap) {
      bottomFloatingWrap.style.transform = "";
    }
    if (mainContentEl) {
      mainContentEl.style.height = "";
    }
    if (currentTab === "search") {
      currentTab = "latest";
      updateActiveTabUI();
      renderCurrentView();
    }
    scrollListToTop();
  }

  function setupEventListeners() {
    // タブ切り替え
    tabButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetTab = btn.dataset.tab;
        if (!targetTab) return;

        currentTab = targetTab;
        updateActiveTabUI();
        renderCurrentView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });

    // 右下の虫眼鏡ボタンで検索バーを開く
    if (searchOpenBtn) {
      searchOpenBtn.addEventListener("click", () => {
        openSearchBar();
      });
    }

    // 検索バーを閉じて元のピルバーに戻す
    if (searchCloseBtn) {
      searchCloseBtn.addEventListener("click", () => {
        closeSearchBar();
      });
    }

    // 検索入力
    if (searchInputEl) {
      searchInputEl.addEventListener("focus", () => {
        suppressAutoScrollUntil = Date.now() + 500;
        window.scrollTo(0, 0);
        startPinLoop();
        updateFloatingBarPosition();
        requestAnimationFrame(() => {
          resetFocusJumpIfNeeded();
          updateFloatingBarPosition();
        });
        setTimeout(() => {
          resetFocusJumpIfNeeded();
          updateFloatingBarPosition();
        }, 120);
        setTimeout(() => {
          resetFocusJumpIfNeeded();
          updateFloatingBarPosition();
        }, 300);
      });

      searchInputEl.addEventListener("blur", () => {
        suppressAutoScrollUntil = 0;
        setTimeout(() => {
          updateFloatingBarPosition();
        }, 100);
      });

      searchInputEl.addEventListener("input", () => {
        updateSearchClearVisibility();
        const q = searchInputEl.value.trim();
        if (q.length > 0) {
          currentTab = "search";
        } else {
          currentTab = "latest";
        }
        renderCurrentView();
        scrollListToTop();
        updateFloatingBarPosition();
        requestAnimationFrame(updateFloatingBarPosition);
        setTimeout(updateFloatingBarPosition, 30);
      });

      searchInputEl.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          searchInputEl.blur();
        }
      });
    }

    // 検索文字クリアボタン
    if (searchClearBtn) {
      searchClearBtn.addEventListener("click", () => {
        if (!searchInputEl) return;
        searchInputEl.value = "";
        updateSearchClearVisibility();
        currentTab = "latest";
        renderCurrentView();
        suppressAutoScrollUntil = Date.now() + 400;
        searchInputEl.focus({ preventScroll: true });
        scrollListToTop();
        updateFloatingBarPosition();
        requestAnimationFrame(updateFloatingBarPosition);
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

    const rawTokens = query.trim().split(/\s+/).filter(Boolean);
    const normTokens = rawTokens.map(normalizeQuery).filter(Boolean);
    if (normTokens.length === 0) return [];

    const exactBracketTerm = `「${query.trim().normalize("NFKC").toLowerCase()}」`;

    const namePrefixMatches = [];
    const namePartialMatches = [];
    const textQuotedMatches = [];
    const textPartialMatches = [];

    for (const card of allCards) {
      const nName = card._normName || "";
      const nRuby = card._normRuby || "";
      const nText = card._normText || "";

      const allMatched = normTokens.every(
        (tk) => nName.includes(tk) || nRuby.includes(tk) || nText.includes(tk)
      );
      if (!allMatched) continue;

      if (normTokens.length === 1 && (nName.startsWith(normQ) || nRuby.startsWith(normQ))) {
        namePrefixMatches.push(card);
      } else if (normTokens.every((tk) => nName.includes(tk) || nRuby.includes(tk))) {
        namePartialMatches.push(card);
      } else if (normTokens.length === 1 && card._rawTextLower && card._rawTextLower.includes(exactBracketTerm)) {
        textQuotedMatches.push(card);
      } else {
        textPartialMatches.push(card);
      }
    }

    return [
      ...namePrefixMatches,
      ...namePartialMatches,
      ...textQuotedMatches,
      ...textPartialMatches,
    ].slice(0, MAX_SEARCH_RESULTS);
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

    const mainRow = document.createElement("div");
    mainRow.className = "card-main-row";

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

    const actionsArea = document.createElement("div");
    actionsArea.className = "card-actions-area";

    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = `card-action-btn expand-btn${isExpanded ? " active" : ""}`;
    expandBtn.setAttribute("aria-label", "カードテキストを表示");
    expandBtn.textContent = isExpanded ? "▲" : "▼";
    expandBtn.addEventListener("click", (e) => {
      e.stopPropagation();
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

    const detailPanel = document.createElement("div");
    detailPanel.className = `card-detail-panel${isExpanded ? "" : " hidden"}`;
    detailPanel.innerHTML = buildDetailPanelHTML(card);
    itemEl.appendChild(detailPanel);

    return itemEl;
  }

  function formatDetailLineBreaks(raw) {
    if (!raw) return "";
    return String(raw)
      .replace(/&lt;br\s*\/?&gt;/gi, "\n")
      .replace(/<br\s*\/?>/gi, "\n")
      .replace(/\r\n/g, "\n")
      .trim();
  }

  // カード種別の判定（魔法使い族と魔法カードを正確に区別）
  function detectFrameType(meta) {
    if (!meta) return "effect";
    if (/魔法】/.test(meta)) return "spell";
    if (/罠】/.test(meta)) return "trap";
    if (meta.includes("リンク")) return "link";
    if (meta.includes("エクシーズ")) return "xyz";
    if (meta.includes("シンクロ")) return "synchro";
    if (meta.includes("融合")) return "fusion";
    if (meta.includes("儀式")) return "ritual";
    if (meta.includes("通常") && !meta.includes("効果")) return "normal";
    return "effect";
  }

  // 上部メタ行（【...】）を色分けHTMLに変換（属性色は優先上書き、Pモンスターはグラデーション）
  function formatColoredMetaHtml(meta) {
    if (!meta) return "";
    const frameType = detectFrameType(meta);
    const isPendulum = meta.includes("ペンデュラム");

    if (frameType === "spell" || frameType === "trap") {
      return `<span class="frame-${frameType}">${escapeHtml(meta)}</span>`;
    }

    const attrClassMap = {
      "光": "attr-light",
      "闇": "attr-dark",
      "炎": "attr-fire",
      "水": "attr-water",
      "風": "attr-wind",
      "地": "attr-earth",
      "神": "attr-divine",
    };

    let innerHtml = escapeHtml(meta);
    innerHtml = innerHtml.replace(/([【/])(光|闇|炎|水|風|地|神)(?=[/】])/g, (_, sep, attr) => {
      const cls = attrClassMap[attr] || "";
      return `${sep}<span class="attr-badge ${cls}">${attr}</span>`;
    });

    if (isPendulum) {
      const baseType = frameType === "link" ? "effect" : frameType;
      return `<span class="pendulum-grad pendulum-${baseType}">${innerHtml}</span>`;
    }
    return `<span class="frame-${frameType}">${innerHtml}</span>`;
  }

  // 本文テキスト（P効果見出し・モンスター効果見出しの色分け）をHTMLに変換
  function formatColoredCardTextHtml(text, meta) {
    if (!text) return "";
    const frameType = detectFrameType(meta);
    const escaped = escapeHtml(text);

    return escaped
      .split("\n")
      .map((line) => {
        if (/^【スケール\d+\/P効果】$|^【P効果】$/.test(line)) {
          return `<span class="p-effect-header">${line}</span>`;
        }
        if (line === "【モンスター効果】") {
          return `<span class="m-effect-header frame-${frameType}">${line}</span>`;
        }
        return line;
      })
      .join("\n");
  }

  function buildDetailPanelHTML(card) {
    const metaText = formatDetailLineBreaks(card.meta);
    const bodyText = formatDetailLineBreaks(card.text);
    const statsText = formatDetailLineBreaks(card.stats);

    let htmlParts = [];

    if (metaText) {
      htmlParts.push(`<div class="card-detail-meta">${formatColoredMetaHtml(metaText)}</div>`);
    }
    if (bodyText) {
      htmlParts.push(`<div class="card-detail-body">${formatColoredCardTextHtml(bodyText, metaText)}</div>`);
    }
    if (statsText) {
      htmlParts.push(`<div class="card-detail-stats">${escapeHtml(statsText)}</div>`);
    }

    if (htmlParts.length === 0) {
      return `<div class="card-detail-empty">テキストデータ未取得のカードです（カード名タップでWikiを開けます）</div>`;
    }

    return htmlParts.join("");
  }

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
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
})();
