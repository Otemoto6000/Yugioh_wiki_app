// 状態管理
let allCards = [];
let currentTab = "latest"; // "latest" | "history" | "favorites" | "search"
let isEditing = false;

// ローカル保存データ（履歴・お気に入り）
let historyList = JSON.parse(localStorage.getItem("yg_wiki_history") || "[]");
let favoriteList = JSON.parse(localStorage.getItem("yg_wiki_favorites") || "[]");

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
const closeSearchBtn = document.getElementById("close-search-btn");
const searchHomeBtn = document.getElementById("search-home-btn");
const navItems = document.querySelectorAll(".nav-item");

// iOS Safari/PWAのキーボード出現時に検索バーをキーボードのすぐ上に固定する処理
function updateSearchBarPosition() {
  if (window.visualViewport) {
    const vv = window.visualViewport;
    const keyboardHeight = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
    if (keyboardHeight > 50) {
      // キーボードが開いている時はキーボードの真上に配置し、左のホームボタンを隠す（参考資料3）
      searchBarContainer.style.bottom = `${keyboardHeight + 8}px`;
      searchHomeBtn.classList.add("hidden");
    } else {
      // キーボードが閉じている時は画面最下部に配置し、左のホームボタンを表示する（参考資料4）
      searchBarContainer.style.bottom = "";
      searchHomeBtn.classList.remove("hidden");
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

// カードリストの描画
function renderList() {
  cardListEl.innerHTML = "";
  let targetCards = [];

  if (currentTab === "latest") {
    pageTitle.textContent = "最新の15件";
    editBtn.classList.add("hidden");
    searchExtras.classList.add("hidden");
    targetCards = allCards.slice(0, 15);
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
    li.onclick = () => openYugiohWiki(card.name);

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

    li.appendChild(infoDiv);

    if (isEditing && (currentTab === "history" || currentTab === "favorites")) {
      const delBtn = document.createElement("button");
      delBtn.className = "delete-btn";
      delBtn.textContent = "削除";
      delBtn.onclick = (e) => removeFromCurrentList(card.name, e);
      li.appendChild(delBtn);
    } else {
      const isFav = favoriteList.some(f => f.name === card.name);
      const starBtn = document.createElement("button");
      starBtn.className = `star-btn ${isFav ? "active" : ""}`;
      starBtn.innerHTML = `<svg viewBox="0 0 24 24"><polygon points="12,2 15.09,8.26 22,9.27 17,14.14 18.18,21.02 12,17.77 5.82,21.02 7,14.14 2,9.27 8.91,8.26"/></svg>`;
      starBtn.onclick = (e) => toggleFavorite(card, e);
      li.appendChild(starBtn);
    }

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

// 検索モードを閉じる
closeSearchBtn.addEventListener("click", () => {
  searchInput.blur();
  searchBarContainer.classList.add("hidden");
  bottomNav.classList.remove("hidden");
  const activeNav = document.querySelector(".nav-item.active");
  currentTab = activeNav ? activeNav.dataset.tab : "latest";
  mainContent.scrollTop = 0;
  renderList();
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

// 検索入力イベント（リアルタイム）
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
