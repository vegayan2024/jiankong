// ========================================================
// QUANT RADAR - Realtime Financial Monitor Client Logic
// Jiankong Edition: Stocks, Benchmark Indices & Hot ETFs
// ========================================================

const state = {
  quotes: [],
  alerts: [],
  announcements: [],
  news: [],
  groups: [],
  mainFilter: 'ALL',   // ALL | INDEX | ETF | THEMES | TERMINAL | A | HK
  groupFilter: 'ALL',  // ALL | INDEX | ETF | THEMES | TERMINAL | <group-name>
  searchQuery: '',
  viewMode: localStorage.getItem('jiankong_view_mode') || 'grouped', // 'grouped' | 'card' | 'table'
  sortMode: localStorage.getItem('jiankong_sort_mode') || 'default', // 'default' | 'pct-desc' | 'pct-asc' | 'volatility'
  onlyHoldings: localStorage.getItem('jiankong_only_holdings') === '1',
  onlyAlerted: localStorage.getItem('jiankong_only_alerted') === '1',
  titleTickerEnabled: localStorage.getItem('jiankong_title_ticker') === '1',
  activeTab: 'tab-alerts',
  newsFilter: 'all',   // 'all' | 'hits'
  pollInterval: null,
  ws: null,
  activeDetailCode: null,
  foldedGroups: new Set((() => {
    try { return JSON.parse(localStorage.getItem('jiankong_folded_groups') || '[]'); } catch { return []; }
  })()),
  themesRanking: null,       // 问财热度排行数据 {window, generated_at, trace_id, items[], ...}
  themesRankingError: null,  // 最近一次获取/刷新失败的真实原因(显式提示, 不静默)
  boardLeadersCache: new Map(),  // 板块头部代表公司二级内容当日缓存 (key=板块code)
  boardPopAnchor: null,      // 当前悬浮面板锚定的热度卡片
  boardPopCode: null,        // 当前悬浮面板展示的板块code
  lastRenderFingerprint: '',
  previousPrices: new Map(),
  stockHistoryCache: new Map(),
  chartInstance: null,
  klineInstance: null,
  chartEngine: localStorage.getItem('jiankong_chart_engine') || 'echarts',
  currentHistoryData: null,
  activeChartMode: 'all',
  activeChartRange: 'all',
  isDrawerExpanded: false,
  features: {},
  soundEnabled: localStorage.getItem('jiankong_sound') !== '0',
  lastBreadthData: null,
  lastSentimentData: null,
  lastAlertIds: new Set(),
};

// DOM Elements Cache
const el = {
  sentimentRadarBar: document.getElementById('sentiment-radar-bar'),
  sentimentScoreVal: document.getElementById('sentiment-score-val'),
  sentimentPhaseBadge: document.getElementById('sentiment-phase-badge'),
  sentimentIcon: document.getElementById('sentiment-icon'),
  sentimentMeterFill: document.getElementById('sentiment-meter-fill'),
  sentimentDesc: document.getElementById('sentiment-desc'),
  radarZtCount: document.getElementById('radar-zt-count'),
  radarDtCount: document.getElementById('radar-dt-count'),
  radarBrokenRate: document.getElementById('radar-broken-rate'),
  radarMaxHeight: document.getElementById('radar-max-height'),
  sentimentLadderChips: document.getElementById('sentiment-ladder-chips'),
  cyqProfitRatio: document.getElementById('cyq-profit-ratio'),
  cyqAvgCost: document.getElementById('cyq-avg-cost'),
  cyqConc90: document.getElementById('cyq-conc-90'),
  cyqConc70: document.getElementById('cyq-conc-70'),
  cyqProfitBarFill: document.getElementById('cyq-profit-bar-fill'),
  cyqProfitMidText: document.getElementById('cyq-profit-mid-text'),
  cyqCanvas: document.getElementById('cyq-canvas'),
  chartKlineEl: document.getElementById('stock-kline-chart'),
  engineToggleGroup: document.getElementById('chart-engine-toggle'),
  btnEngineKline: document.getElementById('btn-engine-kline'),
  btnEngineEcharts: document.getElementById('btn-engine-echarts'),
  updateTimer: document.getElementById('update-timer'),
  marketFullDatetime: document.getElementById('market-full-datetime'),
  marketSessionBadge: document.getElementById('market-session-badge'),
  sessionLiveTime: document.getElementById('session-live-time'),
  sessionStatusText: document.getElementById('session-status-text'),
  matrixTimeVal: document.getElementById('matrix-time-val'),
  compassSummaryText: document.getElementById('compass-summary-text'),
  tipSentiment: document.getElementById('tip-sentiment'),
  tipAdvice: document.getElementById('tip-advice'),
  tipMarketCap: document.getElementById('tip-market-cap'),
  tipGrowthValue: document.getElementById('tip-growth-value'),
  tipHkStyle: document.getElementById('tip-hk-style'),
  tipIntradayStatus: document.getElementById('tip-intraday-status'),
  ahCoreIndicesList: document.getElementById('ah-core-indices-list'),
  wsPulseDot: document.getElementById('ws-pulse-dot'),
  industryStaleBanner: document.getElementById('industry-stale-banner'),
  metricTotal: document.getElementById('metric-total'),
  metricUp: document.getElementById('metric-up'),
  metricDown: document.getElementById('metric-down'),
  metricFlat: document.getElementById('metric-flat'),
  metricAlerts: document.getElementById('metric-alerts'),
  filteredCount: document.getElementById('filtered-count'),
  cardsContainer: document.getElementById('cards-container'),
  tableContainer: document.getElementById('table-container'),
  tableBody: document.getElementById('table-body'),
  marketFilter: document.getElementById('market-filter'),
  groupSelect: document.getElementById('group-select'),
  viewMode: document.getElementById('view-mode'),
  searchInput: document.getElementById('search-input'),
  searchClear: document.getElementById('search-clear'),
  themeInsightSection: document.getElementById('theme-insight-section'),
  themeInsightPromptBar: document.getElementById('theme-insight-prompt-bar'),
  themeInsightGrid: document.getElementById('theme-insight-grid'),
  btnToggleInsightExpand: document.getElementById('btn-toggle-insight-expand'),
  boardLeadersPop: document.getElementById('board-leaders-pop'),
  alertsList: document.getElementById('alerts-list'),
  announcementsList: document.getElementById('announcements-list'),
  newsList: document.getElementById('news-list'),
  badgeAlerts: document.getElementById('badge-alerts-count'),
  badgeAnn: document.getElementById('badge-ann-count'),
  badgeNews: document.getElementById('badge-news-count'),
  btnNewsAll: document.getElementById('btn-news-all'),
  btnNewsHits: document.getElementById('btn-news-hits'),
  newsCountAll: document.getElementById('news-count-all'),
  newsCountHits: document.getElementById('news-count-hits'),
  btnRefreshNews: document.getElementById('btn-refresh-news'),
  btnClearAlerts: document.getElementById('btn-clear-alerts'),
  modalAdd: document.getElementById('modal-add'),
  btnAddStock: document.getElementById('btn-add-stock'),
  btnCloseModal: document.getElementById('btn-close-modal'),
  btnCancelModal: document.getElementById('btn-cancel-modal'),
  formAddStock: document.getElementById('form-add-stock'),
  inputAssetType: document.getElementById('input-asset-type'),
  inputCode: document.getElementById('input-code'),
  inputName: document.getElementById('input-name'),
  inputGroup: document.getElementById('input-group'),
  inputThreshold: document.getElementById('input-threshold'),
  inputThresholdRange: document.getElementById('input-threshold-range'),
  btnCheckCode: document.getElementById('btn-check-code'),
  codePreview: document.getElementById('code-preview'),
  btnRefresh: document.getElementById('btn-refresh'),
  refreshIcon: document.getElementById('refresh-icon'),
  // Drawer
  drawerDetail: document.getElementById('drawer-detail'),
  drawerOverlay: document.getElementById('drawer-overlay'),
  drawerTitle: document.getElementById('drawer-title'),
  drawerCode: document.getElementById('drawer-code'),
  drawerBadge: document.getElementById('drawer-badge'),
  drawerSpecs: document.getElementById('drawer-specs'),
  drawerAnns: document.getElementById('drawer-anns'),
  drawerNews: document.getElementById('drawer-news'),
  drawerAlerts: document.getElementById('drawer-alerts'),
  btnCloseDrawer: document.getElementById('btn-close-drawer'),
  btnExpandDrawer: document.getElementById('btn-expand-drawer'),
  // Stock Chart elements
  chartIpoTag: document.getElementById('chart-ipo-tag'),
  chartStatusPill: document.getElementById('chart-status-pill'),
  chartLoading: document.getElementById('stock-chart-loading'),
  chartEl: document.getElementById('stock-history-chart'),
  hudPriceDays: document.getElementById('hud-price-days'),
  hudPriceVal: document.getElementById('hud-price-val'),
  hudPriceLow: document.getElementById('hud-price-low'),
  hudPriceHigh: document.getElementById('hud-price-high'),
  hudPbPct: document.getElementById('hud-pb-pct'),
  hudPbVal: document.getElementById('hud-pb-val'),
  hudPbMin: document.getElementById('hud-pb-min'),
  hudPbMax: document.getElementById('hud-pb-max'),
  hudPePct: document.getElementById('hud-pe-pct'),
  hudPeVal: document.getElementById('hud-pe-val'),
  hudPeMin: document.getElementById('hud-pe-min'),
  hudPeMax: document.getElementById('hud-pe-max'),
  hudRoeSrc: document.getElementById('hud-roe-src'),
  hudRoeVal: document.getElementById('hud-roe-val'),
  hudRoeAvg: document.getElementById('hud-roe-avg'),
  hudRoeQuarter: document.getElementById('hud-roe-quarter'),
  chartModeTabs: document.getElementById('chart-mode-tabs'),
  chartRangeTabs: document.getElementById('chart-range-tabs'),
  // Quick Threshold Modal
  modalThreshold: document.getElementById('modal-threshold'),
  thCodeTitle: document.getElementById('th-code-title'),
  thInputVal: document.getElementById('th-input-val'),
  thInputRange: document.getElementById('th-input-range'),
  btnSubmitTh: document.getElementById('btn-submit-th'),
  btnCancelTh: document.getElementById('btn-cancel-th'),
  btnCloseTh: document.getElementById('btn-close-th'),
  thInputCost: document.getElementById('th-input-cost'),
  thInputShares: document.getElementById('th-input-shares'),
  // Toast
  toastContainer: document.getElementById('toast-container')
};

let currentEditingCode = null;

// 统一前端 API 请求封装：自动校验 HTTP 状态并解析真实错误详情，杜绝静默假成功
async function apiRequest(url, options = {}) {
  const resp = await fetch(url, options);
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const ct = resp.headers.get('content-type') || '';
      if (ct.includes('application/json')) {
        const errJson = await resp.json();
        detail = errJson.detail || errJson.message || errJson.error || detail;
      } else {
        const errTxt = await resp.text();
        if (errTxt) detail = errTxt.slice(0, 200);
      }
    } catch (_) {}
    throw new Error(detail);
  }
  return resp.json();
}

// HTML / URL / JS 内联参数安全转义工具 (防 XSS 与 DOM 破坏)
function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeUrl(url) {
  if (!url) return '';
  const trimmed = String(url).trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return escapeHtml(trimmed);
  }
  return '';
}

function escapeJsArg(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '&quot;')
    .replace(/</g, '\\x3c')
    .replace(/>/g, '\\x3e');
}

function debounce(fn, delay = 120) {
  let timer = null;
  return function(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), delay);
  };
}

// ==========================================
// Initialization
// ==========================================
async function initApp() {
  bindEvents();
  try {
    const fResp = await fetch('/api/features');
    if (fResp.ok) {
      const fJson = await fResp.json();
      state.features = fJson.data || {};
    }
  } catch (e) {
    console.debug('Load features failed, use defaults', e);
  }
  await loadGroups();
  await refreshData();
  await fetchThemesSummary();
  updateThemeInsightVisibility();
  setupWebSocket();

  // 3-second high-frequency poll for ultra reliability
  state.pollInterval = setInterval(refreshData, 3000);
  // 题材时效指标每 5 分钟同步一次 (交易日 10:00 自动重算后及时上屏)
  setInterval(fetchThemesSummary, 5 * 60 * 1000);
}

// ==========================================
// Event Listeners
// ==========================================
function bindEvents() {
  // Main Category / Market Filter Buttons
  if (el.marketFilter) {
    el.marketFilter.addEventListener('click', (e) => {
      const btn = e.target.closest('.seg-btn');
      if (!btn) return;
      el.marketFilter.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.mainFilter = btn.dataset.filter;
      updateThemeInsightVisibility();
      renderMatrix();
    });
  }

  // Sector / Subcategory Select Dropdown
  if (el.groupSelect) {
    el.groupSelect.addEventListener('change', (e) => {
      state.groupFilter = e.target.value;
      updateThemeInsightVisibility();
      renderMatrix();
    });
  }

  // Toggle Theme Insight Expand Button
  if (el.btnToggleInsightExpand) {
    el.btnToggleInsightExpand.addEventListener('click', () => {
      toggleThemeInsight();
    });
  }

  // View Mode Switcher (Grouped vs Flat Grid vs Table)
  if (el.viewMode) {
    // 恢复持久化的视图模式 UI 状态
    if (state.viewMode !== 'grouped') {
      el.viewMode.querySelectorAll('.seg-btn').forEach(b => {
        b.classList.toggle('active', b.dataset.view === state.viewMode);
      });
      if (state.viewMode === 'table') {
        if (el.cardsContainer) el.cardsContainer.style.display = 'none';
        if (el.tableContainer) el.tableContainer.style.display = 'block';
      } else if (state.viewMode === 'card') {
        if (el.cardsContainer) {
          el.cardsContainer.style.display = 'grid';
          el.cardsContainer.className = 'cards-grid';
        }
        if (el.tableContainer) el.tableContainer.style.display = 'none';
      }
    }

    el.viewMode.addEventListener('click', (e) => {
      const btn = e.target.closest('.seg-btn');
      if (!btn) return;
      el.viewMode.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.viewMode = btn.dataset.view;
      if (state.viewMode !== 'docking') {
        localStorage.setItem('jiankong_view_mode', state.viewMode);
      }
      if (state.viewMode === 'docking') {
        initDockingLayout();
        return;
      }
      disableDockingLayout();
      if (state.viewMode === 'table') {
        el.cardsContainer.style.display = 'none';
        el.tableContainer.style.display = 'block';
      } else if (state.viewMode === 'card') {
        el.cardsContainer.style.display = 'grid';
        el.cardsContainer.className = 'cards-grid';
        el.tableContainer.style.display = 'none';
      } else {
        el.cardsContainer.style.display = 'flex';
        el.cardsContainer.className = 'cards-grouped-container';
        el.tableContainer.style.display = 'none';
      }
      renderMatrix();
    });
  }

  // Search Input (with debounce for silky smooth typing)
  if (el.searchInput) {
    const debouncedSearch = debounce(() => {
      renderMatrix();
    }, 120);

    el.searchInput.addEventListener('input', (e) => {
      state.searchQuery = e.target.value.trim().toLowerCase();
      el.searchClear.style.display = state.searchQuery ? 'flex' : 'none';
      debouncedSearch();
    });
  }

  if (el.searchClear) {
    el.searchClear.addEventListener('click', () => {
      el.searchInput.value = '';
      state.searchQuery = '';
      el.searchClear.style.display = 'none';
      renderMatrix();
      el.searchInput.focus();
    });
  }

  // Keyboard shortcut '/' to focus search, ESC to close modals/drawers
  window.addEventListener('keydown', (e) => {
    if (e.key === '/' && document.activeElement !== el.searchInput) {
      e.preventDefault();
      el.searchInput.focus();
    } else if (e.key === 'Escape') {
      closeAllModals();
    }
  });

  // Sort Chips (仅绑定带 data-sort 的排序按钮)
  document.querySelectorAll('.sort-chip[data-sort]').forEach(chip => {
    chip.classList.toggle('active', chip.dataset.sort === state.sortMode);
    chip.addEventListener('click', () => {
      document.querySelectorAll('.sort-chip[data-sort]').forEach(c => c.classList.remove('active'));
      chip.classList.add('active');
      state.sortMode = chip.dataset.sort;
      localStorage.setItem('jiankong_sort_mode', state.sortMode);
      renderMatrix();
    });
  });

  // 快捷过滤: 仅持仓 / 仅异动 / 全部折叠展开
  const btnOnlyHoldings = document.getElementById('btn-filter-holdings');
  const btnOnlyAlerted = document.getElementById('btn-filter-alerted');
  const btnToggleAllFold = document.getElementById('btn-toggle-all-fold');

  if (btnOnlyHoldings) {
    btnOnlyHoldings.classList.toggle('active', state.onlyHoldings);
    btnOnlyHoldings.addEventListener('click', () => {
      state.onlyHoldings = !state.onlyHoldings;
      localStorage.setItem('jiankong_only_holdings', state.onlyHoldings ? '1' : '0');
      btnOnlyHoldings.classList.toggle('active', state.onlyHoldings);
      renderMatrix();
    });
  }

  if (btnOnlyAlerted) {
    btnOnlyAlerted.classList.toggle('active', state.onlyAlerted);
    btnOnlyAlerted.addEventListener('click', () => {
      state.onlyAlerted = !state.onlyAlerted;
      localStorage.setItem('jiankong_only_alerted', state.onlyAlerted ? '1' : '0');
      btnOnlyAlerted.classList.toggle('active', state.onlyAlerted);
      renderMatrix();
    });
  }

  if (btnToggleAllFold) {
    btnToggleAllFold.addEventListener('click', () => {
      const allGroups = Array.from(new Set(state.quotes.map(q => q.group || '自选')));
      const allFolded = allGroups.length > 0 && allGroups.every(g => state.foldedGroups.has(g));
      if (allFolded) {
        state.foldedGroups.clear();
        btnToggleAllFold.textContent = '⇕ 全部折叠';
      } else {
        allGroups.forEach(g => state.foldedGroups.add(g));
        btnToggleAllFold.textContent = '⇕ 全部展开';
      }
      localStorage.setItem('jiankong_folded_groups', JSON.stringify(Array.from(state.foldedGroups)));
      renderMatrix();
    });
  }

  // 浏览器标签页标题实时盯盘开关
  const btnTitleTicker = document.getElementById('btn-title-ticker');
  if (btnTitleTicker) {
    btnTitleTicker.classList.toggle('is-active-toggle', state.titleTickerEnabled);
    btnTitleTicker.addEventListener('click', () => {
      state.titleTickerEnabled = !state.titleTickerEnabled;
      localStorage.setItem('jiankong_title_ticker', state.titleTickerEnabled ? '1' : '0');
      btnTitleTicker.classList.toggle('is-active-toggle', state.titleTickerEnabled);
      updateBrowserTitleTicker();
      showToast(state.titleTickerEnabled ? '已开启标签页标题实时盯盘' : '已关闭标签页标题实时盯盘', 'info');
    });
  }

  // 添加标的：模糊联想搜索下拉
  const suggestDropdown = document.getElementById('code-suggest-dropdown');
  if (el.inputCode && suggestDropdown) {
    const doSuggest = debounce(async (kw) => {
      const q = (kw || '').trim();
      if (!q || q.length < 1) {
        suggestDropdown.style.display = 'none';
        return;
      }
      try {
        const resp = await fetch(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=10`);
        const res = await resp.json();
        const list = (res && res.data) || [];
        if (!list.length) {
          suggestDropdown.style.display = 'none';
          return;
        }
        suggestDropdown.innerHTML = list.map(item => `
          <div class="code-suggest-item" data-code="${escapeHtml(item.code)}" data-name="${escapeHtml(item.name)}" data-type="${escapeHtml(item.asset_type || 'stock')}">
            <div class="suggest-left">
              <span class="suggest-code">${escapeHtml(item.code)}</span>
              <span class="suggest-name">${escapeHtml(item.name)}</span>
            </div>
            <span class="suggest-meta">${item.asset_type === 'etf' ? 'ETF' : (item.market || 'A股')}</span>
          </div>
        `).join('');
        suggestDropdown.style.display = 'block';
      } catch (err) {
        suggestDropdown.style.display = 'none';
      }
    }, 220);

    el.inputCode.addEventListener('input', (e) => {
      doSuggest(e.target.value);
    });

    suggestDropdown.addEventListener('click', (e) => {
      const itemEl = e.target.closest('.code-suggest-item');
      if (!itemEl) return;
      el.inputCode.value = itemEl.dataset.code || '';
      if (el.inputName) el.inputName.value = itemEl.dataset.name || '';
      if (el.inputAssetType && itemEl.dataset.type) {
        el.inputAssetType.value = itemEl.dataset.type;
      }
      suggestDropdown.style.display = 'none';
    });

    document.addEventListener('click', (e) => {
      if (!e.target.closest('#modal-add')) return;
      if (!e.target.closest('#input-code') && !e.target.closest('#code-suggest-dropdown')) {
        suggestDropdown.style.display = 'none';
      }
    });
  }

  // 详情抽屉：保存复盘笔记 / 买卖点逻辑
  const btnSaveNote = document.getElementById('btn-save-note');
  const noteInput = document.getElementById('drawer-note-input');
  if (btnSaveNote && noteInput) {
    const saveNoteAction = async () => {
      if (!state.activeDetailCode) return;
      const code = state.activeDetailCode;
      const noteText = noteInput.value;
      const statusEl = document.getElementById('drawer-note-status');
      try {
        btnSaveNote.disabled = true;
        const resp = await fetch(`/api/watchlist/${encodeURIComponent(code)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ note: noteText }),
        });
        if (!resp.ok) throw new Error('保存失败');
        const target = state.quotes.find(q => q.code === code);
        if (target) target.note = noteText.trim();
        if (statusEl) statusEl.textContent = `已保存 (${new Date().toLocaleTimeString('zh-CN', { hour12: false })})`;
        renderMatrix();
        showToast('复盘笔记已保存', 'success');
      } catch (err) {
        showToast(`保存笔记失败: ${err.message}`, 'error');
      } finally {
        btnSaveNote.disabled = false;
      }
    };
    btnSaveNote.addEventListener('click', saveNoteAction);
    noteInput.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        saveNoteAction();
      }
    });
  }

  // Right Side Intel Tabs
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      const targetPane = document.getElementById(btn.dataset.tab);
      if (targetPane) targetPane.classList.add('active');
      state.activeTab = btn.dataset.tab;
    });
  });

  // Clear Alerts
  if (el.btnClearAlerts) {
    el.btnClearAlerts.addEventListener('click', async () => {
      try {
        const resp = await fetch('/api/alerts/clear', { method: 'POST' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        state.alerts = [];
        renderAlerts();
        el.metricAlerts.textContent = '0';
        el.badgeAlerts.textContent = '0';
        showToast('已清空所有异动预警', 'info');
      } catch (err) {
        showToast('清空失败: ' + err.message, 'error');
      }
    });
  }

  // Refresh Button
  if (el.btnRefresh) {
    el.btnRefresh.addEventListener('click', async () => {
      if (el.refreshIcon) el.refreshIcon.classList.add('rotating');
      const ok = await refreshData(true);
      setTimeout(() => {
        if (el.refreshIcon) el.refreshIcon.classList.remove('rotating');
      }, 600);
      if (ok) {
        showToast('行情与情报数据已刷新', 'success');
      } else {
        showToast('刷新失败：后端服务暂不可达', 'error');
      }
    });
  }

  // 7x24 News Segmented Filters & Instant Refresh
  if (el.btnNewsAll) {
    el.btnNewsAll.addEventListener('click', () => switchNewsFilter('all'));
  }
  if (el.btnNewsHits) {
    el.btnNewsHits.addEventListener('click', () => switchNewsFilter('hits'));
  }
  if (el.btnRefreshNews) {
    el.btnRefreshNews.addEventListener('click', async () => {
      try {
        el.btnRefreshNews.textContent = '⏳...';
        const resp = await fetch('/api/news/refresh', { method: 'POST' });
        const res = await resp.json();
        if (res.status === 'success') {
          state.news = res.data || [];
          renderNews();
          showToast(`7x24快讯已刷新 (共 ${res.total} 条，命中自选 ${res.hit_count} 条)`, 'success');
        }
      } catch (e) {
        showToast('快讯刷新异常: ' + e.message, 'error');
      } finally {
        el.btnRefreshNews.textContent = '🔄 刷新';
      }
    });
  }

  // Add Stock Modal
  if (el.btnAddStock) el.btnAddStock.addEventListener('click', openAddModal);
  if (el.btnCloseModal) el.btnCloseModal.addEventListener('click', closeAllModals);
  if (el.btnCancelModal) el.btnCancelModal.addEventListener('click', closeAllModals);

  // Asset Type change in Add Modal -> set smart defaults
  if (el.inputAssetType) {
    el.inputAssetType.addEventListener('change', (e) => {
      const type = e.target.value;
      if (type === 'index') {
        el.inputThreshold.value = '1.5';
        el.inputThresholdRange.value = '1.5';
        el.inputGroup.value = '主要指数';
        el.inputCode.placeholder = '如 000300.SH, 399006.SZ, HSI.HK';
      } else if (type === 'etf') {
        el.inputThreshold.value = '2.5';
        el.inputThresholdRange.value = '2.5';
        el.inputGroup.value = '热点ETF';
        el.inputCode.placeholder = '如 518880.SH, 159995.SZ';
      } else {
        el.inputThreshold.value = '3.5';
        el.inputThresholdRange.value = '3.5';
        el.inputGroup.value = '自选';
        el.inputCode.placeholder = '如 600519.SH, 00700.HK, 002408.SZ';
      }
    });
  }

  // Add Modal Slider sync
  if (el.inputThresholdRange && el.inputThreshold) {
    el.inputThresholdRange.addEventListener('input', (e) => {
      el.inputThreshold.value = e.target.value;
    });
    el.inputThreshold.addEventListener('input', (e) => {
      el.inputThresholdRange.value = e.target.value;
    });
  }

  // Code Check in Add Modal
  if (el.btnCheckCode) el.btnCheckCode.addEventListener('click', checkAssetCode);
  if (el.inputCode) el.inputCode.addEventListener('blur', checkAssetCode);

  // Submit Add Stock
  if (el.formAddStock) {
    el.formAddStock.addEventListener('submit', async (e) => {
      e.preventDefault();
      const assetType = el.inputAssetType.value;
      const code = el.inputCode.value.trim();
      const name = el.inputName.value.trim();
      const group = el.inputGroup.value.trim() || (assetType === 'index' ? '主要指数' : (assetType === 'etf' ? '热点ETF' : '自选'));
      const threshold = parseFloat(el.inputThreshold.value) || 3.0;

      try {
        const resp = await fetch('/api/watchlist/add', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, name: name || null, group, threshold, asset_type: assetType })
        });
        const res = await resp.json();
        if (resp.ok) {
          closeAllModals();
          await loadGroups();
          await refreshData(true);
          showToast(`已成功添加 [${code}] 进入监控矩阵`, 'success');
        } else {
          showToast('添加失败: ' + (res.detail || '未知错误'), 'error');
        }
      } catch (err) {
        showToast('请求错误: ' + err.message, 'error');
      }
    });
  }

  // Quick Threshold Modal Listeners
  if (el.thInputRange && el.thInputVal) {
    el.thInputRange.addEventListener('input', (e) => el.thInputVal.value = e.target.value);
    el.thInputVal.addEventListener('input', (e) => el.thInputRange.value = e.target.value);
  }
  if (el.btnCloseTh) el.btnCloseTh.addEventListener('click', closeAllModals);
  if (el.btnCancelTh) el.btnCancelTh.addEventListener('click', closeAllModals);
  if (el.btnSubmitTh) {
    el.btnSubmitTh.addEventListener('click', async () => {
      if (!currentEditingCode) return;
      const newTh = parseFloat(el.thInputVal.value);
      if (isNaN(newTh) || newTh <= 0) {
        showToast('请输入有效阈值', 'error');
        return;
      }
      const payload = { threshold: newTh };
      if (el.thInputCost && el.thInputCost.value !== '') {
        const cp = parseFloat(el.thInputCost.value);
        if (!isNaN(cp) && cp >= 0) payload.cost_price = cp;
      }
      if (el.thInputShares && el.thInputShares.value !== '') {
        const sh = parseFloat(el.thInputShares.value);
        if (!isNaN(sh) && sh >= 0) payload.shares = sh;
      }
      try {
        await apiRequest(`/api/watchlist/${encodeURIComponent(currentEditingCode)}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const target = state.quotes.find(q => q.code === currentEditingCode);
        if (target) {
          target.threshold = newTh;
          if (payload.cost_price !== undefined) target.cost_price = payload.cost_price > 0 ? payload.cost_price : null;
          if (payload.shares !== undefined) target.shares = payload.shares > 0 ? payload.shares : null;
          if (target.cost_price && target.price > 0) {
            target.pnl_pct = Number((((target.price - target.cost_price) / target.cost_price) * 100).toFixed(2));
            target.pnl_amount = target.shares ? Number(((target.price - target.cost_price) * target.shares).toFixed(2)) : null;
          } else {
            target.pnl_pct = null;
            target.pnl_amount = null;
          }
        }
        closeAllModals();
        renderMatrix();
        showToast(`已保存 [${currentEditingCode}] 预警阈值与持仓设置`, 'success');
      } catch (err) {
        showToast('修改失败: ' + err.message, 'error');
      }
    });
  }

  // Detail Drawer Listeners
  if (el.btnCloseDrawer) el.btnCloseDrawer.addEventListener('click', closeDrawer);
  if (el.drawerOverlay) el.drawerOverlay.addEventListener('click', closeDrawer);
  if (el.btnExpandDrawer) el.btnExpandDrawer.addEventListener('click', toggleDrawerExpand);

  // Stock History Chart Controls
  if (el.engineToggleGroup) {
    el.engineToggleGroup.querySelectorAll('.engine-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        el.engineToggleGroup.querySelectorAll('.engine-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.chartEngine = btn.dataset.engine;
        localStorage.setItem('jiankong_chart_engine', state.chartEngine);
        // KLineChart 仅支持纯K线+VOL+MACD；切到 KLineChart 时同步切到股价走势 Tab
        if (state.chartEngine === 'kline' && state.activeChartMode !== 'price') {
          state.activeChartMode = 'price';
          if (el.chartModeTabs) {
            el.chartModeTabs.querySelectorAll('.chart-ctrl-btn').forEach(b => {
              b.classList.toggle('active', b.dataset.mode === 'price');
            });
          }
        }
        renderActiveChart();
      });
    });
  }

  if (el.chartModeTabs) {
    el.chartModeTabs.querySelectorAll('.chart-ctrl-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        el.chartModeTabs.querySelectorAll('.chart-ctrl-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.activeChartMode = btn.dataset.mode;
        // 综合全景 / 估值轨迹 / ROE 需要 ECharts 多轴能力，自动切到 ECharts 引擎
        if (state.activeChartMode !== 'price' && state.chartEngine === 'kline') {
          state.chartEngine = 'echarts';
          localStorage.setItem('jiankong_chart_engine', 'echarts');
        }
        renderActiveChart();
      });
    });
  }

  if (el.chartRangeTabs) {
    el.chartRangeTabs.querySelectorAll('.chart-ctrl-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        el.chartRangeTabs.querySelectorAll('.chart-ctrl-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.activeChartRange = btn.dataset.range;
        renderActiveChart();
      });
    });
  }

  window.addEventListener('resize', () => {
    if (state.chartInstance) {
      state.chartInstance.resize();
    }
    if (state.klineInstance) {
      state.klineInstance.resize();
    }
  });

  // 鼠标悬浮标的卡片/行时采用 250ms 防抖预加载，杜绝快速划过引发并发风暴
  let hoverPrefetchTimer = null;
  let lastHoverCode = null;
  document.addEventListener('mouseover', (e) => {
    const target = e.target.closest('[data-stock-code], .stock-card, .dense-table tr');
    if (!target) return;
    const code = target.dataset.stockCode || target.getAttribute('data-code');
    if (!code || code === lastHoverCode) return;
    lastHoverCode = code;
    if (hoverPrefetchTimer) clearTimeout(hoverPrefetchTimer);
    hoverPrefetchTimer = setTimeout(() => {
      prefetchStockHistory(code);
    }, 250);
  }, { passive: true });
}

// ==========================================
// Intelligent History Prefetching Engine (含在途去重 + 并发上限 <= 2)
// ==========================================
const inFlightHistoryCodes = new Set();
let activePrefetchCount = 0;
const MAX_CONCURRENT_PREFETCH = 2;

function prefetchStockHistory(code) {
  if (!code) return;
  if (state.stockHistoryCache.has(code) || inFlightHistoryCodes.has(code)) return;
  if (activePrefetchCount >= MAX_CONCURRENT_PREFETCH) return;

  inFlightHistoryCodes.add(code);
  activePrefetchCount += 1;
  fetch(`/api/stock/${encodeURIComponent(code)}/history`)
    .then(r => r.ok ? r.json() : null)
    .then(data => {
      if (data && data.status === 'success') {
        state.stockHistoryCache.set(code, data);
      }
    })
    .catch(() => {})
    .finally(() => {
      inFlightHistoryCodes.delete(code);
      activePrefetchCount = Math.max(0, activePrefetchCount - 1);
    });
}
window.prefetchStockHistory = prefetchStockHistory;

// ==========================================
// Code Online Verification
// ==========================================
async function checkAssetCode() {
  const code = el.inputCode.value.trim();
  if (!code) return;
  try {
    el.codePreview.style.display = 'block';
    el.codePreview.textContent = '🔍 正在联网查询标的信息...';
    const resp = await fetch(`/api/check-code/${encodeURIComponent(code)}`);
    const data = await resp.json();
    if (data.valid) {
      const unit = data.asset_type === 'index' ? '点' : '元';
      el.codePreview.innerHTML = `✅ 识别成功: <strong>${data.name}</strong> [${data.asset_type.toUpperCase()}] (${data.code}) | 最新值: ${data.price} ${unit}`;
      if (!el.inputName.value) {
        el.inputName.value = data.name;
      }
      if (data.asset_type) {
        el.inputAssetType.value = data.asset_type;
      }
    } else {
      el.codePreview.textContent = '⚠️ ' + (data.message || '未能识别的代码');
    }
  } catch (err) {
    el.codePreview.textContent = '❌ 检测异常: ' + err.message;
  }
}

// ==========================================
// Modal & Drawer Helpers
// ==========================================
function openAddModal() {
  closeAllModals();
  el.modalAdd.style.display = 'flex';
  el.inputCode.value = '';
  el.inputName.value = '';
  el.codePreview.style.display = 'none';
  el.inputCode.focus();
}

function openThresholdModal(code, currentTh) {
  closeAllModals();
  currentEditingCode = code;
  el.thCodeTitle.textContent = code;
  el.thInputVal.value = currentTh;
  el.thInputRange.value = currentTh;
  const target = state.quotes.find(q => q.code === code);
  if (el.thInputCost) el.thInputCost.value = (target && target.cost_price) ? target.cost_price : '';
  if (el.thInputShares) el.thInputShares.value = (target && target.shares) ? target.shares : '';
  el.modalThreshold.style.display = 'flex';
}
window.openThresholdModal = openThresholdModal;

function openDrawer(code) {
  state.activeDetailCode = code;
  const noteInput = document.getElementById('drawer-note-input');
  const noteStatus = document.getElementById('drawer-note-status');
  const target = state.quotes.find(q => q.code === code);
  if (noteInput) {
    noteInput.value = (target && target.note) ? target.note : '';
  }
  if (noteStatus) {
    noteStatus.textContent = (target && target.note) ? '已加载本地笔记 (Ctrl+Enter 保存)' : '已持久化至 watchlist.json';
  }
  el.drawerOverlay.style.display = 'block';
  el.drawerDetail.style.display = 'flex';
  loadStockDetail(code);
}
window.openDrawer = openDrawer;

function closeDrawer() {
  el.drawerOverlay.style.display = 'none';
  el.drawerDetail.style.display = 'none';
  el.drawerDetail.classList.remove('is-expanded');
  state.isDrawerExpanded = false;
  if (el.btnExpandDrawer) el.btnExpandDrawer.textContent = '⛶ 展开';
  state.activeDetailCode = null;
}

function toggleDrawerExpand() {
  state.isDrawerExpanded = !state.isDrawerExpanded;
  el.drawerDetail.classList.toggle('is-expanded', state.isDrawerExpanded);
  if (el.btnExpandDrawer) {
    el.btnExpandDrawer.textContent = state.isDrawerExpanded ? '⛶ 还原' : '⛶ 展开';
  }
  setTimeout(() => {
    if (state.chartInstance) {
      state.chartInstance.resize();
    }
    if (state.klineInstance) {
      state.klineInstance.resize();
    }
  }, 260);
}

function closeAllModals() {
  if (el.modalAdd) el.modalAdd.style.display = 'none';
  if (el.modalThreshold) el.modalThreshold.style.display = 'none';
  closeBoardLeadersPop();
  closeDrawer();
}

// ==========================================
// Toast Notifications
// ==========================================
function showToast(message, type = 'info') {
  if (!el.toastContainer) return;
  const toast = document.createElement('div');
  toast.className = 'toast';
  const icon = type === 'success' ? '✅' : (type === 'error' ? '❌' : 'ℹ️');
  toast.innerHTML = `<span>${icon}</span><span>${escapeHtml(message)}</span>`;
  el.toastContainer.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transition = 'opacity 0.3s';
    setTimeout(() => toast.remove(), 300);
  }, 2500);
}

// ==========================================
// Stock Detail Drawer Loader
// ==========================================
function renderDrawerRealtimeSpecs(stock) {
  if (!stock || !el.drawerSpecs) return;
  const badge = getBadgeInfo(stock);
  el.drawerBadge.className = badge.className;
  el.drawerBadge.textContent = badge.text;

  const unit = stock.asset_type === 'index' ? '点' : (stock.market === 'HK' ? 'HK$' : '¥');
  const hasPct = typeof stock.pct_change === 'number' && !Number.isNaN(stock.pct_change);
  const pct = hasPct ? stock.pct_change : 0;
  const color = hasPct ? (pct > 0 ? 'var(--c-up)' : (pct < 0 ? 'var(--c-down)' : 'var(--text-main)')) : 'var(--text-muted)';
  const hasHigh = typeof stock.high === 'number' && stock.high > 0;
  const hasLow = typeof stock.low === 'number' && stock.low > 0;

  el.drawerSpecs.innerHTML = `
    <div class="spec-item">
      <span class="spec-label">最新价/点数</span>
      <span class="spec-val" style="color:${color}; font-size:16px;">${escapeHtml(unit)} ${escapeHtml(formatPrice(stock))}</span>
    </div>
    <div class="spec-item">
      <span class="spec-label">当日涨跌幅</span>
      <span class="spec-val" style="color:${color};">${hasPct ? `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%` : '--'}</span>
    </div>
    <div class="spec-item">
      <span class="spec-label">今日最高</span>
      <span class="spec-val">${hasHigh ? `${escapeHtml(unit)} ${stock.high.toFixed(2)}` : '--'}</span>
    </div>
    <div class="spec-item">
      <span class="spec-label">今日最低</span>
      <span class="spec-val">${hasLow ? `${escapeHtml(unit)} ${stock.low.toFixed(2)}` : '--'}</span>
    </div>
    <div class="spec-item">
      <span class="spec-label">预警阈值比例</span>
      <span class="spec-val">±${Number(stock.threshold || 3.0)}%</span>
    </div>
    <div class="spec-item">
      <span class="spec-label">所属分类</span>
      <span class="spec-val">${escapeHtml(stock.group || '自选')}</span>
    </div>
  `;
  renderOrderbook(stock);
}

async function loadStockDetail(code) {
  const stock = state.quotes.find(q => q.code === code);
  el.drawerTitle.textContent = stock ? stock.name : code;
  el.drawerCode.textContent = code;
  
  if (stock) {
    renderDrawerRealtimeSpecs(stock);
  }

  // 仅在打开抽屉或切换标的时加载历史图表，周期轮询仅局部刷新实时指标卡不重置视野
  loadStockHistoryAndChart(code);

  // Fetch detailed announcements and news for this asset
  try {
    const resp = await fetch(`/api/stock/${encodeURIComponent(code)}`);
    if (resp.ok) {
      const data = await resp.json();
      const res = data.data;

      // Render matching announcements
      if (res.announcements && res.announcements.length) {
        el.drawerAnns.innerHTML = res.announcements.map(ann => {
          const href = safeUrl(ann.url);
          return `
          <div class="feed-card">
            <div class="feed-top">
              <span class="feed-tag tag-info">巨潮官方信披</span>
              <span class="feed-time">📅 ${escapeHtml(ann.time || '')}</span>
            </div>
            <div class="feed-title">${escapeHtml(ann.title)}</div>
            ${href ? `<a href="${href}" target="_blank" rel="noopener noreferrer" class="feed-link">📄 下载查看公告原文 (PDF) &rarr;</a>` : ''}
          </div>
        `;
        }).join('');
      } else {
        el.drawerAnns.innerHTML = `<div class="empty-state" style="padding:20px;"><p>今日暂无针对此标的的法定披露公告</p></div>`;
      }

      // Render matching news
      if (res.news && res.news.length) {
        el.drawerNews.innerHTML = res.news.map(n => `
          <div class="feed-card">
            <div class="feed-top">
              <span class="feed-tag tag-info">7x24电报</span>
              <span class="feed-time">⚡ ${escapeHtml(n.datetime || n.time || '')}</span>
            </div>
            <div class="feed-body">${escapeHtml(n.content)}</div>
          </div>
        `).join('');
      } else {
        el.drawerNews.innerHTML = `<div class="empty-state" style="padding:20px;"><p>暂未匹配到此标的的实时电报</p></div>`;
      }

      // Render matching alerts
      if (res.alerts && res.alerts.length) {
        el.drawerAlerts.innerHTML = res.alerts.map(a => `
          <div class="feed-card">
            <div class="feed-top">
              <span class="feed-tag ${a.level === 'URGENT' ? 'tag-urgent' : 'tag-alert'}">${escapeHtml(a.level)}</span>
              <span class="feed-time">🕒 ${escapeHtml(a.time)}</span>
            </div>
            <div class="feed-body">${escapeHtml(a.message)}</div>
          </div>
        `).join('');
      } else {
        el.drawerAlerts.innerHTML = `<div class="empty-state" style="padding:20px;"><p>此标的暂未触发盘中剧烈异动</p></div>`;
      }
    }
  } catch (err) {
    console.warn('获取标的详情异常:', err);
  }
}

// ==========================================
// Stock History & Valuation (PB, PE, ROE) Chart Engine
// ==========================================
async function loadStockHistoryAndChart(code) {
  if (!el.chartEl) return;
  
  if (el.chartLoading) el.chartLoading.style.display = 'flex';
  if (el.chartStatusPill) el.chartStatusPill.textContent = '正在获取历史走势与估值...';

  // 重置 HUD 状态，避免残留前序标的数值
  if (el.hudPriceVal) el.hudPriceVal.textContent = '-';
  if (el.hudPbVal) el.hudPbVal.textContent = '-';
  if (el.hudPeVal) el.hudPeVal.textContent = '-';
  if (el.hudRoeVal) el.hudRoeVal.textContent = '-%';

  try {
    let data = state.stockHistoryCache.get(code);
    if (!data) {
      const resp = await fetch(`/api/stock/${encodeURIComponent(code)}/history`);
      if (resp.ok) {
        data = await resp.json();
        if (data.status === 'success') {
          state.stockHistoryCache.set(code, data);
        }
      }
    }

    if (data && data.status === 'success') {
      state.currentHistoryData = data;
      const s = data.summary || {};

      // 1. 更新 HUD 统计指标卡
      if (el.chartIpoTag) {
        el.chartIpoTag.textContent = s.ipo_date ? `上市首日: ${s.ipo_date}` : '全时序';
      }
      if (el.chartStatusPill) {
        const totalLen = (data.monthly_history?.length || 0);
        el.chartStatusPill.textContent = `时序: ${totalLen} 个月度点 (${s.ipo_date || ''} ~ ${s.latest_date || ''})`;
      }

      // HUD Price (按市场/资产类型区分单位)
      const pPrefix = s.asset_type === 'index' ? '' : (s.market === 'HK' ? 'HK$ ' : '¥');
      const pSuffix = s.asset_type === 'index' ? ' 点' : '';
      if (el.hudPriceDays) el.hudPriceDays.textContent = s.total_months ? `上市 ${s.total_months} 月` : (s.total_days ? `${s.total_days} 天` : '至今');
      if (el.hudPriceVal) el.hudPriceVal.textContent = s.latest_price ? `${pPrefix}${Number(s.latest_price).toFixed(2)}${pSuffix}` : '-';
      if (el.hudPriceLow) el.hudPriceLow.textContent = `低: ${pPrefix}${Number(s.lowest_price || 0).toFixed(2)}${pSuffix}`;
      if (el.hudPriceHigh) el.hudPriceHigh.textContent = `高: ${pPrefix}${Number(s.highest_price || 0).toFixed(2)}${pSuffix}`;

      // HUD PB
      if (el.hudPbPct) el.hudPbPct.textContent = s.pb_percentile !== null && s.pb_percentile !== undefined ? `分位 ${s.pb_percentile}%` : '分位 -%';
      if (el.hudPbVal) el.hudPbVal.textContent = s.latest_pb !== null && s.latest_pb !== undefined ? Number(s.latest_pb).toFixed(2) : '-';
      if (el.hudPbMin) el.hudPbMin.textContent = `低: ${s.min_pb !== null && s.min_pb !== undefined ? Number(s.min_pb).toFixed(2) : '-'}`;
      if (el.hudPbMax) el.hudPbMax.textContent = `高: ${s.max_pb !== null && s.max_pb !== undefined ? Number(s.max_pb).toFixed(2) : '-'}`;

      // HUD PE
      if (el.hudPePct) {
        if (s.pe_status && s.pe_status.includes('亏损')) {
          el.hudPePct.textContent = '亏损 (PE<0)';
          el.hudPePct.style.color = 'var(--c-down, #f43f5e)';
        } else {
          el.hudPePct.textContent = s.pe_percentile !== null && s.pe_percentile !== undefined ? `分位 ${s.pe_percentile}%` : '分位 -%';
          el.hudPePct.style.color = '';
        }
      }
      if (el.hudPeVal) el.hudPeVal.textContent = s.latest_pe !== null && s.latest_pe !== undefined ? Number(s.latest_pe).toFixed(2) : '-';
      if (el.hudPeMin) el.hudPeMin.textContent = `低: ${s.min_pe !== null && s.min_pe !== undefined ? Number(s.min_pe).toFixed(2) : '-'}`;
      if (el.hudPeMax) el.hudPeMax.textContent = `高: ${s.max_pe !== null && s.max_pe !== undefined ? Number(s.max_pe).toFixed(2) : '-'}`;

      // HUD ROE
      if (s.roe_status === 'N/A(指数/ETF)') {
        if (el.hudRoeVal) el.hudRoeVal.textContent = 'N/A (指数/ETF)';
        if (el.hudRoeAvg) el.hudRoeAvg.textContent = '历年均值: 不适用';
        if (el.hudRoeQuarter) el.hudRoeQuarter.textContent = '指数/ETF 无财报 ROE';
      } else {
        if (el.hudRoeVal) el.hudRoeVal.textContent = s.latest_roe !== null && s.latest_roe !== undefined ? `${Number(s.latest_roe).toFixed(2)}%` : '-%';
        if (el.hudRoeAvg) el.hudRoeAvg.textContent = `历年均值: ${s.avg_roe !== null && s.avg_roe !== undefined ? Number(s.avg_roe).toFixed(2) + '%' : '-'}`;
        if (el.hudRoeQuarter) {
          const lastRoe = data.roe_history && data.roe_history.length ? data.roe_history[data.roe_history.length - 1] : null;
          el.hudRoeQuarter.textContent = lastRoe ? `报告期: ${lastRoe.date}` : '';
        }
      }

      // 2. 渲染图表 (支持专业 KLineChart 与经典 ECharts 双引擎)
      renderActiveChart();

      // 3. 渲染微观筹码结构与筹码峰 (CYQ)
      if (data.cyq) {
        renderCyqChipDistribution(data.cyq, s.latest_price);
      }
    } else {
      if (el.chartStatusPill) el.chartStatusPill.textContent = '暂无历史走势数据';
    }
  } catch (err) {
    console.error('获取标的历史走势与估值失败:', err);
    if (el.chartStatusPill) el.chartStatusPill.textContent = '获取数据异常';
  } finally {
    if (el.chartLoading) el.chartLoading.style.display = 'none';
  }
}

// ==========================================
// Microstructure Chip Distribution (CYQ) Canvas Renderer
// ==========================================
function renderCyqChipDistribution(cyq, latestPrice) {
  if (!cyq) return;
  const statusEl = document.getElementById('cyq-chip-status');
  const isInsufficient = cyq.status === 'insufficient_data' || cyq.profit_ratio === null || cyq.profit_ratio === undefined;
  if (statusEl) statusEl.textContent = isInsufficient ? '历史K线不足' : '计算完成 (120日)';
  
  const pRatio = isInsufficient ? null : cyq.profit_ratio;
  if (el.cyqProfitRatio) el.cyqProfitRatio.textContent = pRatio !== null ? `${pRatio}%` : '--%';
  if (el.cyqAvgCost) el.cyqAvgCost.textContent = (typeof cyq.avg_cost === 'number' && cyq.avg_cost > 0) ? `¥${cyq.avg_cost.toFixed(2)}` : '¥--';
  if (el.cyqConc90) el.cyqConc90.textContent = (typeof cyq.concentration_90 === 'number') ? `${cyq.concentration_90.toFixed(2)}%` : '--%';
  if (el.cyqConc70) el.cyqConc70.textContent = (typeof cyq.concentration_70 === 'number') ? `${cyq.concentration_70.toFixed(2)}%` : '--%';

  if (el.cyqProfitBarFill) el.cyqProfitBarFill.style.width = pRatio !== null ? `${pRatio}%` : '0%';
  if (el.cyqProfitMidText) el.cyqProfitMidText.textContent = pRatio !== null ? `当前获利盘: ${pRatio}%` : '当前获利盘: --';

  const canvas = el.cyqCanvas;
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const bins = cyq.bins || [];
  if (!bins.length) return;

  const binCount = bins.length;
  const binWidth = w / binCount;
  const maxDensity = Math.max(...bins.map(b => b.density || 0), 0.1);

  // 绘制 60 档筹码直方柱 (赤红获利，翠绿套牢)
  bins.forEach((b, i) => {
    const x = i * binWidth;
    const barHeight = Math.max(3, (b.density / maxDensity) * (h - 24));
    const y = h - barHeight - 16;

    ctx.fillStyle = b.is_profit ? 'rgba(239, 68, 68, 0.85)' : 'rgba(34, 197, 94, 0.75)';
    ctx.fillRect(x + 1, y, Math.max(1, binWidth - 1), barHeight);
  });

  // 标出当前价格竖虚线与标签
  const curPrice = latestPrice || cyq.latest_price;
  if (curPrice && bins.length >= 2) {
    const minP = bins[0].price;
    const maxP = bins[bins.length - 1].price;
    const priceRatio = Math.max(0, Math.min(1, (curPrice - minP) / (maxP - minP || 1)));
    const curX = priceRatio * w;

    ctx.strokeStyle = '#2563eb';
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 2]);
    ctx.beginPath();
    ctx.moveTo(curX, 4);
    ctx.lineTo(curX, h - 16);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = '#1d4ed8';
    ctx.font = 'bold 10px monospace';
    ctx.fillText(`现价: ¥${Number(curPrice).toFixed(2)}`, Math.min(curX + 4, w - 85), 14);
  }

  // 绘制底部价格标尺
  ctx.fillStyle = '#94a3b8';
  ctx.font = '9px monospace';
  ctx.fillText(`¥${bins[0].price}`, 4, h - 4);
  ctx.fillText(`平均成本 ¥${cyq.avg_cost}`, w / 2 - 35, h - 4);
  ctx.fillText(`¥${bins[bins.length - 1].price}`, w - 50, h - 4);
}

// ==========================================
// A股短线情绪周期全景看板渲染器
// ==========================================
function renderSentimentRadar(s) {
  if (!s) return;
  const isError = s.status === 'error' || s.sentiment_score === null || s.sentiment_score === undefined;
  if (el.sentimentScoreVal) el.sentimentScoreVal.textContent = isError ? '--' : s.sentiment_score;
  if (el.sentimentPhaseBadge) {
    el.sentimentPhaseBadge.textContent = s.sentiment_phase || (isError ? '数据不可用' : '正常波动');
    if (s.sentiment_color) {
      el.sentimentPhaseBadge.style.color = s.sentiment_color;
      el.sentimentPhaseBadge.style.borderColor = s.sentiment_color;
    }
  }
  if (el.sentimentIcon) el.sentimentIcon.textContent = s.sentiment_icon || (isError ? '⚠️' : '🚀');
  if (el.sentimentMeterFill) {
    el.sentimentMeterFill.style.width = isError ? '0%' : `${Math.min(Math.max(s.sentiment_score, 5), 100)}%`;
  }
  if (el.sentimentDesc) {
    const staleTag = s.is_stale && s.trade_date ? `[缓存:${s.trade_date}] ` : '';
    el.sentimentDesc.textContent = `${staleTag}${s.sentiment_desc || '暂无短线情绪描述'}`;
  }
  if (el.radarZtCount) {
    el.radarZtCount.textContent = (s.zt_count !== null && s.zt_count !== undefined) ? `${s.zt_count}家` : '--';
  }
  if (el.radarDtCount) {
    el.radarDtCount.textContent = (s.dt_count !== null && s.dt_count !== undefined) ? `${s.dt_count}家` : '--';
  }
  if (el.radarBrokenRate) {
    el.radarBrokenRate.textContent = (s.broken_board_rate !== null && s.broken_board_rate !== undefined) ? `${s.broken_board_rate}%` : '--';
  }
  if (el.radarMaxHeight) {
    el.radarMaxHeight.textContent = (s.max_height !== null && s.max_height !== undefined && s.max_height > 0) ? `${s.max_height}板 🏆` : '--';
  }
  const mb = s.market_breadth || {};
  state.lastBreadthData = mb;
  state.lastSentimentData = s;
  const bText = document.getElementById('radar-breadth-text');
  const bAmt = document.getElementById('radar-total-amount');
  const bUp = document.getElementById('breadth-up-bar');
  const bFlat = document.getElementById('breadth-flat-bar');
  const bDown = document.getElementById('breadth-down-bar');
  if (bText) {
    if (mb.status === 'success' && mb.up_count !== null && mb.down_count !== null) {
      bText.innerHTML = `<span style="color:var(--c-up);">↑${mb.up_count}</span> <span style="color:var(--c-down);">↓${mb.down_count}</span>`;
      const tot = mb.total_count || (mb.up_count + mb.down_count + (mb.flat_count || 0));
      if (tot > 0 && bUp && bFlat && bDown) {
        bUp.style.width = `${(mb.up_count / tot * 100).toFixed(1)}%`;
        bFlat.style.width = `${((mb.flat_count || 0) / tot * 100).toFixed(1)}%`;
        bDown.style.width = `${(mb.down_count / tot * 100).toFixed(1)}%`;
      }
    } else {
      bText.textContent = '-- / --';
    }
  }
  if (bAmt) {
    bAmt.textContent = (mb.total_amount_yi !== null && mb.total_amount_yi !== undefined) ? `${mb.total_amount_yi}亿` : '--';
  }

  if (el.sentimentLadderChips) {
    const echelons = s.echelons || [];
    if (echelons.length) {
      el.sentimentLadderChips.innerHTML = echelons.map(ech => {
        const stocks = ech.stocks || [];
        const firstStock = stocks.length ? stocks[0] : null;
        const count = ech.count || stocks.length;
        const name = firstStock ? firstStock.name : '';
        const code = firstStock ? firstStock.code : '';
        const more = count > 1 ? `<span class="chip-more">+${count - 1}</span>` : '';
        const titleTooltip = `${ech.label} (${count}只): ${stocks.map(st => (st.status === '炸板' || st.status === '未封板') ? `${st.name}(${st.status})` : st.name).join('、')}`;
        return `
          <div class="ladder-chip-item" onclick="openDrawer('${escapeJsArg(code)}')" title="${escapeHtml(titleTooltip)}">
            <strong class="chip-h">${escapeHtml(ech.label)}</strong>
            <span class="chip-name">${escapeHtml(name)}</span>
            ${more}
          </div>
        `;
      }).join('');
    } else {
      el.sentimentLadderChips.innerHTML = `<span class="ladder-loading-text">今日暂无连板梯队数据</span>`;
    }
  }
}

// ==========================================
// GridStack 自由分屏工作区编排器
// ==========================================
let gridStackInstance = null;
function initDockingLayout() {
  const mainEl = document.querySelector('.main-content');
  const watchSec = document.querySelector('.watchlist-section');
  const intelSec = document.querySelector('.intel-section');
  if (!mainEl || !watchSec || !intelSec || typeof window.GridStack === 'undefined') {
    showToast('自由分屏组件加载中，请稍候', 'info');
    return;
  }
  if (!gridStackInstance) {
    mainEl.classList.add('grid-stack');
    watchSec.classList.add('grid-stack-item');
    watchSec.setAttribute('gs-w', '8');
    watchSec.setAttribute('gs-h', '12');
    watchSec.setAttribute('gs-x', '0');
    watchSec.setAttribute('gs-y', '0');
    
    intelSec.classList.add('grid-stack-item');
    intelSec.setAttribute('gs-w', '4');
    intelSec.setAttribute('gs-h', '12');
    intelSec.setAttribute('gs-x', '8');
    intelSec.setAttribute('gs-y', '0');

    gridStackInstance = window.GridStack.init({
      cellHeight: 70,
      margin: 8,
      animate: true,
      float: true
    }, mainEl);
  }
  showToast('🗔 自由分屏编排模式已启用，支持面板拖拽与缩放', 'success');
}

function disableDockingLayout() {
  if (gridStackInstance) {
    try {
      gridStackInstance.destroy(false);
      gridStackInstance = null;
    } catch(e) {}
    const mainEl = document.querySelector('.main-content');
    const watchSec = document.querySelector('.watchlist-section');
    const intelSec = document.querySelector('.intel-section');
    if (mainEl) mainEl.classList.remove('grid-stack');
    if (watchSec) {
      watchSec.classList.remove('grid-stack-item');
      watchSec.removeAttribute('gs-w');
      watchSec.removeAttribute('gs-h');
      watchSec.removeAttribute('gs-x');
      watchSec.removeAttribute('gs-y');
    }
    if (intelSec) {
      intelSec.classList.remove('grid-stack-item');
      intelSec.removeAttribute('gs-w');
      intelSec.removeAttribute('gs-h');
      intelSec.removeAttribute('gs-x');
      intelSec.removeAttribute('gs-y');
    }
  }
}

// ==========================================
// Dual Chart Engine Dispatcher
// ==========================================
function renderActiveChart() {
  const mode = state.activeChartMode || 'all';
  if (mode === 'minute') {
    if (el.chartKlineEl && el.chartEl) {
      el.chartKlineEl.style.display = 'none';
      el.chartEl.style.display = 'block';
    }
    if (el.btnEngineKline && el.btnEngineEcharts) {
      el.btnEngineKline.classList.remove('active');
      el.btnEngineEcharts.classList.add('active');
    }
    const legendEl = document.getElementById('chart-legend-banner');
    if (legendEl) {
      legendEl.innerHTML = `
        <span class="legend-chip"><span class="legend-dot" style="background:#2563eb;"></span> 分时价格线</span>
        <span class="legend-chip"><span class="legend-dot" style="background:#d97706;"></span> 分时均价线</span>
        <span class="legend-chip"><span class="legend-dot" style="background:#94a3b8;"></span> 昨收参考虚线</span>
      `;
    }
    if (state.activeDetailCode) {
      loadAndRenderMinuteChart(state.activeDetailCode);
    }
    return;
  }

  const preferEngine = (mode !== 'price') ? 'echarts' : (state.chartEngine || 'echarts');
  const hasKline = typeof window.klinecharts !== 'undefined';
  const useKline = preferEngine === 'kline' && hasKline && mode === 'price';

  if (el.chartKlineEl && el.chartEl) {
    if (useKline) {
      el.chartKlineEl.style.display = 'block';
      el.chartEl.style.display = 'none';
      renderKLineChart();
    } else {
      el.chartKlineEl.style.display = 'none';
      el.chartEl.style.display = 'block';
      renderStockHistoryChart();
    }
  }

  // Update legend banner dynamically
  const legendEl = document.getElementById('chart-legend-banner');
  if (legendEl) {
    if (useKline) {
      legendEl.innerHTML = `
        <span class="legend-chip"><span class="legend-dot" style="background:#ef4444;"></span> 专业K线 (红涨绿跌)</span>
        <span class="legend-chip"><span class="legend-dot" style="background:#2563eb;"></span> 成交量 VOL (MA5/10/20)</span>
        <span class="legend-chip"><span class="legend-dot" style="background:#7c3aed;"></span> MACD (12, 26, 9)</span>
        <span class="legend-chip" style="color:var(--text-muted);">提示: 切换「综合全景 / 估值轨迹 / ROE」将自动以多轴折线图展示</span>
      `;
    } else {
      legendEl.innerHTML = `
        <span class="legend-chip"><span class="legend-dot dot-price"></span> 股票走势线 (半透明深蓝)</span>
        <span class="legend-chip"><span class="legend-dot dot-pe"></span> 市盈率 PE (赤红)</span>
        <span class="legend-chip"><span class="legend-dot dot-pb"></span> 市净率 PB (翡翠绿)</span>
        <span class="legend-chip"><span class="legend-dot dot-roe"></span> 净资产收益率 ROE (紫色阶梯)</span>
      `;
    }
  }

  // Update button active state
  if (el.btnEngineKline && el.btnEngineEcharts) {
    el.btnEngineKline.classList.toggle('active', useKline);
    el.btnEngineEcharts.classList.toggle('active', !useKline);
  }
}

function renderKLineChart() {
  if (typeof window.klinecharts === 'undefined' || !el.chartKlineEl) return;
  const data = state.currentHistoryData;
  if (!data) return;

  const range = state.activeChartRange || 'all';
  const mode = state.activeChartMode || 'all';

  // 1. 确定时间截断点
  let cutoffDate = '1970-01-01';
  const fmtLocalDate = (dt) => {
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, '0');
    const day = String(dt.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  };
  const now = new Date();
  if (range === '1y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 1);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '3y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 3);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '5y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 5);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '10y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 10);
    cutoffDate = fmtLocalDate(d);
  }

  // 2. 选取适宜粒度的价格序列
  let rawKlines = [];
  if ((range === '1y' || range === '3y') && data.daily_history && data.daily_history.length) {
    rawKlines = data.daily_history.filter(k => k.date >= cutoffDate);
  } else {
    rawKlines = (data.monthly_history || []).filter(k => k.date >= cutoffDate);
    if (!rawKlines.length && data.daily_history) {
      rawKlines = data.daily_history.filter(k => k.date >= cutoffDate);
    }
  }

  if (!rawKlines.length) return;

  // 转换为 KLineChart 标准数据格式
  const klineList = rawKlines.map(k => {
    const ts = new Date(k.date).getTime();
    const open = Number(k.open || k.close);
    const close = Number(k.close);
    const high = Number(k.high || Math.max(open, close));
    const low = Number(k.low || Math.min(open, close));
    const volume = Number(k.volume || 0);
    const turnover = Number(k.amount || 0);
    return {
      timestamp: ts,
      open,
      high,
      low,
      close,
      volume,
      turnover
    };
  }).sort((a, b) => a.timestamp - b.timestamp);

  // 初始化 KLineChart 实例
  if (!state.klineInstance) {
    try {
      state.klineInstance = window.klinecharts.init(el.chartKlineEl, {
        styles: {
          grid: {
            show: true,
            horizontal: { color: 'rgba(226, 232, 240, 0.7)' },
            vertical: { color: 'rgba(226, 232, 240, 0.7)' }
          },
          candle: {
            type: 'candle_solid',
            bar: {
              upColor: '#ef4444',
              downColor: '#10b981',
              noChangeColor: '#64748b',
              upBorderColor: '#ef4444',
              downBorderColor: '#10b981',
              noChangeBorderColor: '#64748b',
              upWickColor: '#ef4444',
              downWickColor: '#10b981',
              noChangeWickColor: '#64748b'
            },
            tooltip: {
              showRule: 'always',
              showType: 'standard',
              labels: ['时间: ', '开: ', '收: ', '高: ', '低: ', '量: ']
            }
          },
          indicator: {
            tooltip: {
              showRule: 'always'
            }
          }
        }
      });

      state.klineInstance.createIndicator('VOL', false, { id: 'pane_vol', height: 75 });
      state.klineInstance.createIndicator('MACD', false, { id: 'pane_macd', height: 75 });
    } catch (e) {
      console.warn('初始化 KLineChart 异常，安全降级至 ECharts:', e);
      state.chartEngine = 'echarts';
      renderActiveChart();
      return;
    }
  }

  try {
    state.klineInstance.applyNewData(klineList);
    setTimeout(() => {
      if (state.klineInstance) state.klineInstance.resize();
    }, 60);
  } catch (err) {
    console.error('KLineChart applyNewData 异常:', err);
  }
}

function renderStockHistoryChart() {
  if (!window.echarts || !el.chartEl) return;
  const data = state.currentHistoryData;
  if (!data) return;

  if (!state.chartInstance) {
    state.chartInstance = echarts.init(el.chartEl);
  }

  const range = state.activeChartRange || 'all';
  const mode = state.activeChartMode || 'all';

  // 1. 确定时间截断点
  let cutoffDate = '1970-01-01';
  const fmtLocalDate = (dt) => {
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, '0');
    const day = String(dt.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  };
  const now = new Date();
  if (range === '1y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 1);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '3y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 3);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '5y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 5);
    cutoffDate = fmtLocalDate(d);
  } else if (range === '10y') {
    const d = new Date(now); d.setFullYear(d.getFullYear() - 10);
    cutoffDate = fmtLocalDate(d);
  }

  // 2. 选取适宜粒度的价格序列 (1年/3年优先高精度日K，5年/10年/全部使用月K)
  let rawKlines = [];
  if ((range === '1y' || range === '3y') && data.daily_history && data.daily_history.length) {
    rawKlines = data.daily_history.filter(k => k.date >= cutoffDate);
  } else {
    rawKlines = (data.monthly_history || []).filter(k => k.date >= cutoffDate);
    if (!rawKlines.length && data.daily_history) {
      rawKlines = data.daily_history.filter(k => k.date >= cutoffDate);
    }
  }

  const dateList = rawKlines.map(k => k.date);
  const priceList = rawKlines.map(k => k.close);

  // 3. 构建 PB & PE 对齐映射
  const valMap = new Map();
  (data.valuation_history || []).forEach(v => {
    if (v.date) valMap.set(v.date, v);
  });
  const sortedValDates = Array.from(valMap.keys()).sort();

  const pbList = [];
  const peList = [];
  for (const d of dateList) {
    let matched = valMap.get(d);
    if (!matched) {
      for (let i = sortedValDates.length - 1; i >= 0; i--) {
        if (sortedValDates[i] <= d) {
          matched = valMap.get(sortedValDates[i]);
          break;
        }
      }
    }
    pbList.push(matched && matched.pb !== null ? matched.pb : null);
    peList.push(matched && matched.pe !== null && matched.pe > 0 && matched.pe < 400 ? matched.pe : null);
  }

  // 4. 构建 ROE 对齐映射
  const roeMap = new Map();
  (data.roe_history || []).forEach(r => {
    if (r.date) roeMap.set(r.date, r.roe);
  });
  const sortedRoeDates = Array.from(roeMap.keys()).sort();

  const roeList = [];
  for (const d of dateList) {
    let matchedRoe = roeMap.get(d);
    if (matchedRoe === undefined) {
      for (let i = sortedRoeDates.length - 1; i >= 0; i--) {
        if (sortedRoeDates[i] <= d) {
          matchedRoe = roeMap.get(sortedRoeDates[i]);
          break;
        }
      }
    }
    roeList.push(matchedRoe !== undefined && matchedRoe !== null ? matchedRoe : null);
  }

  // 5. 配置坐标轴与图表序列
  let yAxisConfig = [];
  let seriesConfig = [];

  // 选中高亮与未选中暗色淡出全局样式规范
  const sharedBlurStyle = {
    lineStyle: {
      opacity: 0.12,
      width: 1.2
    },
    itemStyle: {
      opacity: 0.08
    },
    areaStyle: {
      opacity: 0.015
    }
  };

  // 1. 股票走势线：半透明科技经典蓝 + 优雅羽化渐变底衬，作为全局走势主基石
  const priceSeriesDef = {
    name: '自上市至今走势',
    type: 'line',
    yAxisIndex: 0,
    data: priceList,
    connectNulls: true,
    sampling: 'lttb',
    smooth: 0.18,
    showSymbol: false,
    lineStyle: {
      color: '#1d4ed8',
      width: 2.4
    },
    areaStyle: {
      color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
        { offset: 0, color: 'rgba(29, 78, 216, 0.22)' },
        { offset: 0.7, color: 'rgba(29, 78, 216, 0.05)' },
        { offset: 1, color: 'rgba(29, 78, 216, 0.00)' }
      ])
    },
    emphasis: {
      focus: 'series',
      blurScope: 'coordinateSystem',
      lineStyle: {
        width: 4.2,
        shadowColor: 'rgba(29, 78, 216, 0.45)',
        shadowBlur: 10
      },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(29, 78, 216, 0.38)' },
          { offset: 1, color: 'rgba(29, 78, 216, 0.05)' }
        ])
      }
    },
    blur: sharedBlurStyle
  };

  // 2. 市盈率 PE 走势线：高饱和赤红 + 平滑插值 + 缺失无缝贯穿 (connectNulls)
  const peSeriesDef = {
    name: '市盈率 PE',
    type: 'line',
    yAxisIndex: (mode === 'all' ? 1 : (mode === 'valuation' ? 1 : 1)),
    data: peList,
    connectNulls: true,
    sampling: 'lttb',
    smooth: 0.22,
    showSymbol: false,
    lineStyle: {
      color: '#dc2626',
      width: 2.2
    },
    emphasis: {
      focus: 'series',
      blurScope: 'coordinateSystem',
      lineStyle: {
        width: 4.2,
        shadowColor: 'rgba(220, 38, 38, 0.5)',
        shadowBlur: 12
      }
    },
    blur: sharedBlurStyle
  };

  // 3. 市净率 PB 走势线：翡翠青绿 + 独立纵轴刻度防压扁 + 连续贯穿
  const pbSeriesDef = {
    name: '市净率 PB',
    type: 'line',
    yAxisIndex: (mode === 'all' ? 2 : (mode === 'valuation' ? 0 : 0)),
    data: pbList,
    connectNulls: true,
    sampling: 'lttb',
    smooth: 0.22,
    showSymbol: false,
    lineStyle: {
      color: '#059669',
      width: 2.2
    },
    emphasis: {
      focus: 'series',
      blurScope: 'coordinateSystem',
      lineStyle: {
        width: 4.2,
        shadowColor: 'rgba(5, 150, 105, 0.5)',
        shadowBlur: 12
      }
    },
    blur: sharedBlurStyle
  };

  // 4. 净资产收益率 ROE：尊贵紫 + 鲜明阶梯 + 微透明收益率基底色块 (极大提升肉眼辨识度)
  const roeSeriesDef = {
    name: '净资产收益率 ROE',
    type: 'line',
    yAxisIndex: (mode === 'all' ? 3 : 0),
    data: roeList,
    connectNulls: true,
    sampling: 'lttb',
    step: 'end',
    showSymbol: true,
    symbol: 'circle',
    symbolSize: 4.5,
    itemStyle: { color: '#7c3aed' },
    lineStyle: {
      color: '#7c3aed',
      width: 2.0
    },
    areaStyle: {
      color: 'rgba(124, 58, 237, 0.07)'
    },
    emphasis: {
      focus: 'series',
      blurScope: 'coordinateSystem',
      lineStyle: {
        width: 3.8,
        shadowColor: 'rgba(124, 58, 237, 0.5)',
        shadowBlur: 12
      },
      itemStyle: {
        color: '#7c3aed',
        borderWidth: 2,
        borderColor: '#fff'
      },
      areaStyle: {
        color: 'rgba(124, 58, 237, 0.22)'
      }
    },
    blur: sharedBlurStyle
  };

  if (mode === 'all') {
    yAxisConfig = [
      {
        type: 'value',
        name: '走势(元)',
        position: 'left',
        scale: true,
        nameTextStyle: {
          color: '#1d4ed8',
          fontSize: 11,
          fontWeight: 700,
          align: 'left',
          padding: [0, 0, 4, 0]
        },
        splitLine: { lineStyle: { color: 'rgba(241, 245, 249, 0.9)' } },
        axisLabel: { color: '#1d4ed8', fontSize: 10, fontWeight: 700 },
        axisLine: { show: true, lineStyle: { color: '#1d4ed8', width: 2 } }
      },
      {
        type: 'value',
        name: '市盈率 PE',
        position: 'right',
        offset: 0,
        scale: true,
        nameTextStyle: {
          color: '#dc2626',
          fontSize: 11,
          fontWeight: 700,
          align: 'right',
          padding: [0, 0, 4, 0]
        },
        splitLine: { show: false },
        axisLabel: { color: '#dc2626', fontSize: 10, fontWeight: 700 },
        axisLine: { show: true, lineStyle: { color: '#dc2626', width: 2 } }
      },
      {
        type: 'value',
        name: '市净率 PB',
        position: 'right',
        offset: 56,
        scale: true,
        nameTextStyle: {
          color: '#059669',
          fontSize: 11,
          fontWeight: 700,
          align: 'right',
          padding: [0, 0, 4, 0]
        },
        splitLine: { show: false },
        axisLabel: { color: '#059669', fontSize: 10, fontWeight: 700 },
        axisLine: { show: true, lineStyle: { color: '#059669', width: 2 } }
      },
      {
        type: 'value',
        name: 'ROE(%)',
        position: 'right',
        offset: 112,
        scale: true,
        nameTextStyle: {
          color: '#7c3aed',
          fontSize: 11,
          fontWeight: 700,
          align: 'right',
          padding: [0, 0, 4, 0]
        },
        splitLine: { show: false },
        axisLabel: { color: '#7c3aed', fontSize: 10, fontWeight: 700, formatter: '{value}%' },
        axisLine: { show: true, lineStyle: { color: '#7c3aed', width: 2 } }
      }
    ];
    seriesConfig = [priceSeriesDef, peSeriesDef, pbSeriesDef, roeSeriesDef];
  } else if (mode === 'price') {
    yAxisConfig = [{
      type: 'value',
      name: '走势(元)',
      position: 'left',
      scale: true,
      nameTextStyle: { color: '#1d4ed8', fontSize: 11, fontWeight: 700 },
      splitLine: { lineStyle: { color: '#f1f5f9' } },
      axisLabel: { color: '#1d4ed8', fontSize: 11, fontWeight: 700 },
      axisLine: { show: true, lineStyle: { color: '#1d4ed8', width: 2 } }
    }];
    seriesConfig = [priceSeriesDef];
  } else if (mode === 'valuation') {
    yAxisConfig = [
      {
        type: 'value',
        name: '市净率 PB',
        position: 'left',
        scale: true,
        nameTextStyle: { color: '#059669', fontSize: 11, fontWeight: 700 },
        splitLine: { lineStyle: { color: '#f1f5f9' } },
        axisLabel: { color: '#059669', fontSize: 11, fontWeight: 700 },
        axisLine: { show: true, lineStyle: { color: '#059669', width: 2 } }
      },
      {
        type: 'value',
        name: '市盈率 PE',
        position: 'right',
        scale: true,
        nameTextStyle: { color: '#dc2626', fontSize: 11, fontWeight: 700 },
        splitLine: { show: false },
        axisLabel: { color: '#dc2626', fontSize: 11, fontWeight: 700 },
        axisLine: { show: true, lineStyle: { color: '#dc2626', width: 2 } }
      }
    ];
    seriesConfig = [pbSeriesDef, peSeriesDef];
  } else if (mode === 'roe') {
    yAxisConfig = [{
      type: 'value',
      name: '净资产收益率 ROE (%)',
      position: 'left',
      scale: true,
      nameTextStyle: { color: '#7c3aed', fontSize: 11, fontWeight: 700 },
      splitLine: { lineStyle: { color: '#f1f5f9' } },
      axisLabel: { color: '#7c3aed', fontSize: 11, fontWeight: 700, formatter: '{value}%' },
      axisLine: { show: true, lineStyle: { color: '#7c3aed', width: 2 } }
    }];
    seriesConfig = [roeSeriesDef];
  }

  const summaryMeta = data.summary || {};
  const pricePrefix = summaryMeta.asset_type === 'index' ? '' : (summaryMeta.market === 'HK' ? 'HK$ ' : '¥ ');
  const priceSuffix = summaryMeta.asset_type === 'index' ? ' 点' : '';
  const hasValData = pbList.some(v => v !== null) || peList.some(v => v !== null);
  const hasRoeData = roeList.some(v => v !== null);
  let emptyGraphic = null;
  if (mode === 'valuation' && !hasValData) {
    emptyGraphic = [{
      type: 'text', left: 'center', top: 'middle',
      style: { text: '当前标的（港股 / 指数 / ETF）暂无 PE/PB 历史估值时序数据', fill: '#64748b', font: '600 13px sans-serif' }
    }];
  } else if (mode === 'roe' && !hasRoeData) {
    emptyGraphic = [{
      type: 'text', left: 'center', top: 'middle',
      style: { text: '当前标的（港股 / 指数 / ETF）暂无 ROE 财务时序数据', fill: '#64748b', font: '600 13px sans-serif' }
    }];
  }

  const option = {
    animationDuration: 300,
    graphic: emptyGraphic,
    legend: {
      show: true,
      top: 6,
      left: 'center',
      itemGap: 16,
      itemWidth: 16,
      itemHeight: 9,
      textStyle: {
        color: '#475569',
        fontSize: 11,
        fontWeight: 600
      },
      selectedMode: 'multiple'
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'cross',
        lineStyle: { color: '#94a3b8', type: 'dashed' }
      },
      backgroundColor: 'rgba(255, 255, 255, 0.96)',
      borderColor: '#cbd5e1',
      borderWidth: 1,
      padding: [8, 12],
      textStyle: { color: '#0f172a' },
      extraCssText: 'box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12); border-radius: 6px;',
      formatter: function(params) {
        if (!params || !params.length) return '';
        const dStr = params[0].axisValue;
        let html = `<div style="font-size:12px; font-weight:700; margin-bottom:6px; color:#0f172a; border-bottom:1px solid #e2e8f0; padding-bottom:4px;">📅 ${dStr}</div>`;
        params.forEach(p => {
          let valStr = p.value !== null && p.value !== undefined ? p.value : null;
          let displayVal = '';
          if (valStr !== null) {
            if (p.seriesName.includes('走势') || p.seriesName.includes('价格')) {
              displayVal = `${pricePrefix}${Number(valStr).toFixed(2)}${priceSuffix}`;
            } else if (p.seriesName.includes('ROE')) {
              displayVal = `${Number(valStr).toFixed(2)}%`;
            } else {
              displayVal = Number(valStr).toFixed(2);
            }
          } else {
            displayVal = '<span style="color:#94a3b8; font-weight:normal;">亏损/未披露</span>';
          }
          html += `<div style="display:flex; justify-content:space-between; gap:16px; margin:3px 0; font-size:11px;">
            <span style="color:#64748b;">${p.marker} ${p.seriesName}</span>
            <span style="font-weight:700; font-family:monospace; color:#0f172a;">${displayVal}</span>
          </div>`;
        });
        return html;
      }
    },
    grid: {
      left: 52,
      right: mode === 'all' ? 172 : 54,
      top: 50,
      bottom: 45
    },
    xAxis: {
      type: 'category',
      data: dateList,
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#cbd5e1' } },
      axisLabel: { color: '#64748b', fontSize: 10 },
      splitLine: { show: false }
    },
    yAxis: yAxisConfig,
    dataZoom: [
      {
        type: 'inside',
        start: 0,
        end: 100
      },
      {
        type: 'slider',
        height: 18,
        bottom: 8,
        borderColor: '#e2e8f0',
        fillerColor: 'rgba(37, 99, 235, 0.12)',
        handleSize: '100%',
        showDetail: false
      }
    ],
    series: seriesConfig
  };

  state.chartInstance.setOption(option, true);
  state.chartInstance.resize();

  // 绑定交互：点击曲线或图例支持持久高亮锁定该线，其他变暗淡；点击空白区域还原
  if (!state.chartInstance.__bindInteractiveEvents) {
    state.chartInstance.__bindInteractiveEvents = true;

    // 点击某条折线时切换锁定高亮
    state.chartInstance.on('click', function(params) {
      if (!params || !params.seriesName) return;
      if (state.lockedSeriesName === params.seriesName) {
        state.lockedSeriesName = null;
        state.chartInstance.dispatchAction({ type: 'downplay' });
      } else {
        state.lockedSeriesName = params.seriesName;
        state.chartInstance.dispatchAction({ type: 'downplay' });
        state.chartInstance.dispatchAction({
          type: 'highlight',
          seriesName: params.seriesName
        });
      }
    });

    // 点击空白背景时取消锁定恢复全部
    state.chartInstance.getZr().on('click', function(event) {
      if (!event.target) {
        state.lockedSeriesName = null;
        state.chartInstance.dispatchAction({ type: 'downplay' });
      }
    });
  }

  // 若当前已有锁定线，在重绘后恢复锁定高亮状态
  if (state.lockedSeriesName) {
    setTimeout(() => {
      if (state.chartInstance && state.lockedSeriesName) {
        state.chartInstance.dispatchAction({
          type: 'highlight',
          seriesName: state.lockedSeriesName
        });
      }
    }, 60);
  }

  setTimeout(() => {
    if (state.chartInstance) state.chartInstance.resize();
  }, 200);
}

// ==========================================
// Groups Loader
// ==========================================
async function loadGroups() {
  try {
    const resp = await fetch('/api/watchlist/groups');
    const data = await resp.json();
    if (data.status === 'success') {
      state.groups = data.data;

      const select = el.groupSelect;
      if (!select) return;

      select.innerHTML = `
        <option value="ALL">全部板块与分类</option>
        <option value="INDEX">📊 主要基准指数</option>
        <option value="ETF">🎯 2年高波动热点ETF</option>
        <option value="THEMES">🔥 风格题材领衔龙头 (高波动)</option>
        <option value="TERMINAL">🛡️ Terminal 周期产业基本盘</option>
      `;

      // Create grouped option tags
      const etfGroup = document.createElement('optgroup');
      etfGroup.label = '── 2年热点高弹性ETF ──';
      const themeGroup = document.createElement('optgroup');
      themeGroup.label = '── 风格题材高波动龙头 ──';
      const cyclicGroup = document.createElement('optgroup');
      cyclicGroup.label = '── 周期产业基本盘 ──';

      state.groups.forEach(g => {
        if (g === '主要指数') return;
        const opt = document.createElement('option');
        opt.value = g;
        opt.textContent = g;

        if (g.startsWith('热点ETF:')) {
          etfGroup.appendChild(opt);
        } else if (g.startsWith('风格:')) {
          themeGroup.appendChild(opt);
        } else {
          cyclicGroup.appendChild(opt);
        }
      });

      if (etfGroup.children.length) select.appendChild(etfGroup);
      if (themeGroup.children.length) select.appendChild(themeGroup);
      if (cyclicGroup.children.length) select.appendChild(cyclicGroup);
    }
  } catch (err) {
    console.error('加载分组失败:', err);
  }
}

// ==========================================
// Data Refresh (Poll + Initial, with Overview API aggregation)
// ==========================================
async function refreshData(manual = false) {
  try {
    let qData = null, aData = null, annData = null, nData = null;

    try {
      // 1. 优先调用高性能聚合接口 (节省 75% 网络往返开销)
      const ovResp = await fetch('/api/overview');
      if (ovResp.ok) {
        const ov = await ovResp.json();
        if (ov.status === 'success') {
          if (ov.sentiment) {
            renderSentimentRadar(ov.sentiment);
          } else {
            fetch('/api/sentiment/summary')
              .then(r => r.ok ? r.json() : null)
              .then(data => { if (data) renderSentimentRadar(data); })
              .catch(() => {});
          }
          qData = {
            status: 'success',
            data: ov.quotes || [],
            total: ov.stats?.total || 0,
            up_count: ov.stats?.up_count || 0,
            down_count: ov.stats?.down_count || 0,
            flat_count: ov.stats?.flat_count || 0,
            updated_at: ov.updated_at
          };
          aData = { status: 'success', data: ov.alerts || [] };
          annData = { status: 'success', data: ov.announcements || [] };
          nData = { status: 'success', data: ov.news || [] };
        }
      }
    } catch (e) {
      console.warn('Overview 聚合接口异常，自动降级至独立接口:', e);
    }

    // 2. 降级容错：若 overview 未成功，回退至独立并发请求
    if (!qData) {
      const [qResp, aResp, annResp, nResp, sResp] = await Promise.all([
        fetch('/api/quotes'),
        fetch('/api/alerts'),
        fetch('/api/announcements'),
        fetch('/api/news'),
        fetch('/api/sentiment/summary').catch(() => null)
      ]);
      if (!qResp.ok) throw new Error(`Quotes HTTP ${qResp.status}`);
      qData = await qResp.json();
      aData = aResp.ok ? await aResp.json() : null;
      annData = annResp.ok ? await annResp.json() : null;
      nData = nResp.ok ? await nResp.json() : null;
      if (sResp && sResp.ok) {
        const sJson = await sResp.json();
        renderSentimentRadar(sJson);
      } else {
        renderSentimentRadar({ status: 'error', sentiment_phase: '接口不可用', sentiment_desc: '未能获取短线情绪数据' });
      }
    }

    if (qData && qData.status === 'success') {
      state.quotes = qData.data;
      if (el.metricTotal) el.metricTotal.textContent = qData.total;
      const filterAllNum = document.getElementById('filter-all-num');
      if (filterAllNum) filterAllNum.textContent = qData.total;
      if (el.metricUp) el.metricUp.textContent = qData.up_count;
      if (el.metricDown) el.metricDown.textContent = qData.down_count;
      if (el.metricFlat) el.metricFlat.textContent = qData.flat_count || 0;
      const fullDt = qData.updated_at || (qData.date ? `${qData.date} ${qData.time}` : '');
      if (el.updateTimer) el.updateTimer.textContent = fullDt;
      if (el.marketFullDatetime) el.marketFullDatetime.textContent = fullDt;
      if (el.matrixTimeVal) el.matrixTimeVal.textContent = fullDt;

      // 仅在首屏加载时为前 4 只标的低并发预热历史缓存，避免每次轮询重复挂定时器
      if (!state.hasPrefetchedInitial && state.quotes && state.quotes.length) {
        state.hasPrefetchedInitial = true;
        state.quotes.slice(0, 4).forEach((s, idx) => {
          setTimeout(() => prefetchStockHistory(s.code), (idx + 1) * 600);
        });
      }
    }

    if (aData && aData.status === 'success') {
      state.alerts = aData.data;
      if (el.metricAlerts) el.metricAlerts.textContent = state.alerts.length;
      if (el.badgeAlerts) el.badgeAlerts.textContent = state.alerts.length;
      renderAlerts();
    }

    if (annData && annData.status === 'success') {
      state.announcements = annData.data;
      if (el.badgeAnn) el.badgeAnn.textContent = state.announcements.length;
      renderAnnouncements();
    }

    if (nData && nData.status === 'success') {
      state.news = nData.data;
      if (el.badgeNews) el.badgeNews.textContent = state.news.length;
      renderNews();
    }

    // 仅首屏或手动刷新时拉取宏观罗盘，日常由 WebSocket TICK 广播同步
    if (!state.hasLoadedMacroCompass || manual) {
      try {
        const compResp = await fetch('/api/macro/compass');
        if (compResp.ok) {
          const compData = await compResp.json();
          if (compData.status === 'success') {
            state.hasLoadedMacroCompass = true;
            renderMacroCompass(compData.data);
          }
        }
      } catch (e) {}
    }

    // 智能局部更新（若无结构变化则执行微补丁更新）
    renderCoreIndicesBar();
    updateBrowserTitleTicker();
    smartUpdateMatrix();

    // 若详情抽屉打开，仅局部刷新实时指标卡，避免重绘图表打断用户缩放视野
    if (state.activeDetailCode) {
      const activeStock = state.quotes.find(q => q.code === state.activeDetailCode);
      if (activeStock) {
        renderDrawerRealtimeSpecs(activeStock);
      }
    }
    return true;
  } catch (err) {
    console.warn('数据拉取异常:', err);
    return false;
  }
}

function renderCoreIndicesBar() {
  if (!el.ahCoreIndicesList || !state.quotes || !state.quotes.length) return;
  const targets = [
    { code: '000001.SH', label: 'A', name: '上证指数' },
    { code: '399001.SZ', label: 'A', name: '深证成指' },
    { code: '399006.SZ', label: 'A', name: '创业板指' },
    { code: '000688.SH', label: 'A', name: '科创50' },
    { code: 'HSI.HK', label: 'HK', name: '恒生指数' },
    { code: 'HSTECH.HK', label: 'HK', name: '恒生科技' },
  ];
  const byCode = new Map(state.quotes.map(q => [q.code, q]));
  el.ahCoreIndicesList.innerHTML = targets.map(t => {
    const q = byCode.get(t.code);
    const hasPrice = q && typeof q.price === 'number' && q.price > 0;
    const hasPct = q && typeof q.pct_change === 'number' && !Number.isNaN(q.pct_change);
    const pct = hasPct ? q.pct_change : 0;
    const cls = hasPct ? (pct > 0 ? 'is-up' : (pct < 0 ? 'is-down' : '')) : '';
    const priceTxt = hasPrice ? q.price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '--';
    const pctTxt = hasPct ? `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%` : '--';
    const timeTip = q && q.update_time ? `行情时间: ${q.update_datetime || q.update_time}` : '暂无行情';
    return `
      <div class="ah-idx-chip ${cls}" onclick="openDrawer('${escapeJsArg(t.code)}')" title="${escapeHtml(timeTip)}">
        <span class="ah-idx-mkt">${t.label}</span>
        <span class="ah-idx-name">${escapeHtml(t.name)}</span>
        <span class="ah-idx-price">${priceTxt}</span>
        <span class="ah-idx-pct">${pctTxt}</span>
      </div>`;
  }).join('');
}

function renderMacroCompass(data) {
  if (!data) return;
  if (data.pill_text && el.compassSummaryText) {
    el.compassSummaryText.textContent = data.pill_text;
  }
  const mc = data.market_cap_style || {};
  const gv = data.growth_value_style || {};
  const hk = data.hk_style || {};

  if (el.tipMarketCap) {
    el.tipMarketCap.textContent = mc.intraday_status || `${mc.bias || '--'} (${mc.benchmark || ''})`;
  }
  if (el.tipGrowthValue) {
    el.tipGrowthValue.textContent = gv.intraday_status || `${gv.bias || '--'} (${gv.benchmark || ''})`;
  }
  if (el.tipHkStyle) {
    el.tipHkStyle.textContent = hk.intraday_status || `${hk.bias || '--'} (${hk.benchmark || ''})`;
  }
  if (el.tipIntradayStatus) {
    el.tipIntradayStatus.textContent = data.last_sync_time ? `最近同步: ${data.last_sync_time}` : '等待实时行情计算...';
  }
  const anchorsEl = document.getElementById('macro-anchors-list');
  if (anchorsEl && Array.isArray(data.macro_anchors) && data.macro_anchors.length) {
    anchorsEl.innerHTML = data.macro_anchors.map(a => {
      const hasPct = typeof a.pct_change === 'number' && !Number.isNaN(a.pct_change);
      const pct = hasPct ? a.pct_change : 0;
      const cls = hasPct ? (pct > 0 ? 'is-up' : (pct < 0 ? 'is-down' : '')) : '';
      const pctTxt = hasPct ? `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%` : '--';
      const priceTxt = `${a.unit || ''}${a.price}`;
      return `
        <div class="ah-idx-chip ${cls}" title="${escapeHtml(a.source || '')} · ${escapeHtml(a.time || '')}">
          <span class="ah-idx-name">${escapeHtml(a.name)}</span>
          <span class="ah-idx-price">${escapeHtml(priceTxt)}</span>
          <span class="ah-idx-pct">${pctTxt}</span>
        </div>`;
    }).join('');
  }
}

// ==========================================
// A/H 交易时段徽章 (交易时间 / 非交易时间标注)
// ==========================================
const SESSION_BADGE_CLASS = {
  morning: 'session-trading',
  afternoon: 'session-trading',
  pre_open: 'session-break',
  lunch: 'session-break',
  pos_auction: 'session-break',
  pos_blocking: 'session-break',
  closing_auction: 'session-break',
  closed: 'session-closed',
  weekend: 'session-closed',
  holiday: 'session-closed',
};

function updateMarketSession(ms) {
  if (!ms || !el.marketSessionBadge) return;
  const cnSess = ms.cn?.session;
  const hkSess = ms.hk?.session;
  let cls = 'session-closed';
  if (ms.is_trading) {
    cls = 'session-trading';
  } else if (cnSess === 'lunch' || hkSess === 'lunch' || cnSess === 'pre_open' || hkSess === 'pos_auction' || hkSess === 'pos_blocking') {
    cls = 'session-break';
  } else {
    cls = SESSION_BADGE_CLASS[cnSess] || SESSION_BADGE_CLASS[hkSess] || 'session-closed';
  }
  el.marketSessionBadge.classList.remove('session-trading', 'session-break', 'session-closed');
  el.marketSessionBadge.classList.add(cls);
  if (el.sessionStatusText) {
    el.sessionStatusText.textContent = `${ms.status_icon || ''} ${ms.status_label || ''}`.trim();
  }
  const tips = [ms.session_label, ms.note].filter(Boolean).join(' · ');
  el.marketSessionBadge.title = tips ? `A/H 交易时段：${tips}` : 'A/H 交易时段';
  renderCallAuctionBar(ms);
  // 服务器时间权威校正（服务器与本机同处北京时间环境，秒级对齐即可）
  if (ms.server_time) {
    const parsed = Date.parse(ms.server_time.replace(' ', 'T'));
    if (!Number.isNaN(parsed)) {
      sessionClockOffsetMs = parsed - Date.now();
    }
  }
}

// 每秒刷新时间点（以服务器时间为准，避免本机时钟漂移）
let sessionClockOffsetMs = 0;
setInterval(() => {
  if (!el.sessionLiveTime) return;
  const now = new Date(Date.now() + sessionClockOffsetMs);
  const pad = (n) => String(n).padStart(2, '0');
  el.sessionLiveTime.textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}, 1000);

// ==========================================
// WebSocket Connection (KPI Dashboard Design Spec)
// ==========================================
let wsHeartbeatTimer = null;
let wsReconnectDelay = 1000;
const WS_MAX_RECONNECT_DELAY = 15000;
let pendingTickMsg = null;
let tickRafId = null;

function setPollingRate(intervalMs) {
  if (state.pollInterval) clearInterval(state.pollInterval);
  state.pollInterval = setInterval(refreshData, intervalMs);
}

function applyPendingTickUpdate() {
  tickRafId = null;
  if (!pendingTickMsg) return;
  const msg = pendingTickMsg;
  pendingTickMsg = null;

  const wsDt = msg.datetime || (msg.date ? `${msg.date} ${msg.timestamp}` : msg.timestamp);
  if (el.updateTimer) el.updateTimer.textContent = wsDt;
  if (el.marketFullDatetime) el.marketFullDatetime.textContent = wsDt;
  if (el.matrixTimeVal) el.matrixTimeVal.textContent = wsDt;
  if (msg.market_session) updateMarketSession(msg.market_session);
  if (msg.macro_compass) {
    renderMacroCompass(msg.macro_compass);
  }

  // 真长连接推送：直接由 WebSocket 刷新行情与统计指标，免除每3秒全量 HTTP 轮询风暴
  if (msg.quotes && msg.quotes.length) {
    state.quotes = msg.quotes;
    if (msg.stats) {
      if (el.metricTotal) el.metricTotal.textContent = msg.stats.total || msg.quotes.length;
      if (el.metricUp) el.metricUp.textContent = msg.stats.up || 0;
      if (el.metricDown) el.metricDown.textContent = msg.stats.down || 0;
      if (el.metricFlat) el.metricFlat.textContent = msg.stats.flat || 0;
      if (el.metricAlerts) el.metricAlerts.textContent = msg.stats.alerts || 0;
    }
    if (msg.alerts && msg.alerts.length) {
      state.alerts = msg.alerts;
      if (el.badgeAlerts) el.badgeAlerts.textContent = msg.alerts.length;
      renderAlerts();
    }
    renderCoreIndicesBar();
    smartUpdateMatrix();
  }
}

function setWsIndicator(mode) {
  if (!el.wsPulseDot) return;
  el.wsPulseDot.classList.remove('is-polling', 'is-disconnected');
  if (mode === 'polling') {
    el.wsPulseDot.classList.add('is-polling');
    el.wsPulseDot.title = 'WebSocket 已断开，当前降级为 HTTP 3秒轮询';
  } else if (mode === 'disconnected') {
    el.wsPulseDot.classList.add('is-disconnected');
    el.wsPulseDot.title = '连接断开';
  } else {
    el.wsPulseDot.title = 'WebSocket 实时推流连接正常';
  }
}

function setupWebSocket() {
  if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws/live`;

  try {
    const ws = new WebSocket(wsUrl);
    state.ws = ws;

    ws.onopen = () => {
      wsReconnectDelay = 1000; // 重置退避延迟
      setWsIndicator('live');
      setPollingRate(30000); // WS 活跃中，降频 HTTP 轮询至 30 秒兜底，消除高频网络风暴
      if (wsHeartbeatTimer) clearInterval(wsHeartbeatTimer);
      wsHeartbeatTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          try {
            ws.send(JSON.stringify({ type: 'ping' }));
          } catch (e) {}
        }
      }, 15000);
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'PONG') {
          return;
        }
        if (msg.type === 'TICK') {
          pendingTickMsg = msg;
          if (!tickRafId) {
            tickRafId = requestAnimationFrame(applyPendingTickUpdate);
          }
        }
      } catch (e) {}
    };

    ws.onclose = () => {
      setWsIndicator('polling');
      setPollingRate(3000); // WS 断开，恢复 3 秒高频 HTTP 轮询保障可用性
      if (wsHeartbeatTimer) {
        clearInterval(wsHeartbeatTimer);
        wsHeartbeatTimer = null;
      }
      const nextDelay = wsReconnectDelay;
      wsReconnectDelay = Math.min(wsReconnectDelay * 2, WS_MAX_RECONNECT_DELAY);
      setTimeout(setupWebSocket, nextDelay);
    };

    ws.onerror = () => {
      setPollingRate(3000);
      try {
        ws.close();
      } catch (e) {}
    };
  } catch (e) {
    console.warn('WebSocket 连接未建立，降级至 HTTP 轮询');
    setPollingRate(3000);
  }
}


// ==========================================
// Filter & Sort Engine
// ==========================================
function getFilteredAndSortedQuotes() {
  let list = [...state.quotes];

  // 1. Primary Filter Buttons
  if (state.mainFilter === 'INDEX') {
    list = list.filter(q => q.asset_type === 'index');
  } else if (state.mainFilter === 'ETF') {
    list = list.filter(q => q.asset_type === 'etf');
  } else if (state.mainFilter === 'THEMES') {
    list = list.filter(q => (q.group || '').startsWith('风格:'));
  } else if (state.mainFilter === 'TERMINAL') {
    list = list.filter(q => q.asset_type === 'stock' && !(q.group || '').startsWith('风格:'));
  } else if (state.mainFilter === 'A') {
    list = list.filter(q => q.asset_type === 'stock' && (q.market === 'SH' || q.market === 'SZ' || q.market === 'BJ'));
  } else if (state.mainFilter === 'HK') {
    list = list.filter(q => q.market === 'HK');
  }

  // 2. Dropdown Group Filter
  if (state.groupFilter === 'INDEX') {
    list = list.filter(q => q.asset_type === 'index');
  } else if (state.groupFilter === 'ETF') {
    list = list.filter(q => q.asset_type === 'etf');
  } else if (state.groupFilter === 'THEMES') {
    list = list.filter(q => (q.group || '').startsWith('风格:'));
  } else if (state.groupFilter === 'TERMINAL') {
    list = list.filter(q => q.asset_type === 'stock' && !(q.group || '').startsWith('风格:'));
  } else if (state.groupFilter !== 'ALL') {
    list = list.filter(q => q.group === state.groupFilter);
  }

  // 3. Search Query Filter
  if (state.searchQuery) {
    const kw = state.searchQuery;
    list = list.filter(q =>
      q.code.toLowerCase().includes(kw) ||
      (q.name && q.name.toLowerCase().includes(kw)) ||
      (q.group && q.group.toLowerCase().includes(kw)) ||
      (q.asset_type && q.asset_type.toLowerCase().includes(kw))
    );
  }

  // 3.5 快捷过滤：仅持仓 / 仅异动
  if (state.onlyHoldings) {
    list = list.filter(q => typeof q.shares === 'number' && q.shares > 0);
  }
  if (state.onlyAlerted) {
    list = list.filter(q => typeof q.pct_change === 'number' && !Number.isNaN(q.pct_change) && Math.abs(q.pct_change) >= (q.threshold || 3.0));
  }

  // 4. Sorting
  if (state.sortMode === 'pct-desc') {
    list.sort((a, b) => (b.pct_change || 0) - (a.pct_change || 0));
  } else if (state.sortMode === 'pct-asc') {
    list.sort((a, b) => (a.pct_change || 0) - (b.pct_change || 0));
  } else if (state.sortMode === 'volatility') {
    list.sort((a, b) => Math.abs(b.pct_change || 0) - Math.abs(a.pct_change || 0));
  } else {
    // Default recommended priority:
    // 0: Personal Watchlist ('自选' / '个人自选')
    // 1: Indices
    // 2: Hot ETFs
    // 3: Style Theme Leaders
    // 4: Terminal Industrial Base Stocks
    const typePriority = { 'index': 1, 'etf': 2, 'stock': 3 };
    list.sort((a, b) => {
      const aIsWatchlist = (a.group === '自选' || a.group === '个人自选');
      const bIsWatchlist = (b.group === '自选' || b.group === '个人自选');
      if (aIsWatchlist && !bIsWatchlist) return -1;
      if (!aIsWatchlist && bIsWatchlist) return 1;

      const pA = typePriority[a.asset_type] || 3;
      const pB = typePriority[b.asset_type] || 3;
      if (pA !== pB) return pA - pB;

      if (a.asset_type === 'stock' && b.asset_type === 'stock') {
        const aIsTheme = (a.group || '').startsWith('风格:');
        const bIsTheme = (b.group || '').startsWith('风格:');
        if (aIsTheme && !bIsTheme) return -1;
        if (!aIsTheme && bIsTheme) return 1;
      }
      return a.code.localeCompare(b.code);
    });
  }

  return list;
}

// ==========================================
// Formatting Helpers
// ==========================================
function formatPrice(item) {
  if (item.price === null || item.price === undefined || item.price <= 0) return '--';
  const p = item.price;
  if (item.asset_type === 'index') {
    return p.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  if (item.asset_type === 'etf') {
    return p >= 10 ? p.toFixed(2) : p.toFixed(3);
  }
  return p.toFixed(2);
}

function getCurrencyPrefix(item) {
  if (item.asset_type === 'index') return '';
  if (item.market === 'HK') return 'HK$ ';
  return '¥ ';
}

function getBadgeInfo(item) {
  if (item.asset_type === 'index') {
    return { className: 'market-badge badge-index', text: '指数' };
  }
  if (item.asset_type === 'etf') {
    return { className: 'market-badge badge-etf', text: 'ETF' };
  }
  if (item.market === 'HK') {
    return { className: 'market-badge badge-hk', text: '港股' };
  }
  return { className: 'market-badge badge-a', text: item.market || 'A股' };
}

function getGroupTagClass(item) {
  if (item.asset_type === 'index') return 'group-tag group-index';
  if (item.asset_type === 'etf') return 'group-tag group-etf';
  if ((item.group || '').startsWith('风格:')) return 'group-tag group-theme';
  return 'group-tag';
}

// ==========================================
// Category & Group Helpers
// ==========================================
function getGroupIcon(groupName) {
  if (groupName === '自选' || groupName === '个人自选') return '⭐';
  if (groupName === '主要指数') return '📊';
  if (groupName.startsWith('热点ETF:大宗') || groupName.startsWith('热点ETF:黄金')) return '🏆';
  if (groupName.startsWith('热点ETF:硬科技') || groupName.startsWith('热点ETF:芯片')) return '💾';
  if (groupName.startsWith('热点ETF:算力') || groupName.startsWith('热点ETF:通信')) return '⚡';
  if (groupName.startsWith('热点ETF:人形机器人')) return '🦾';
  if (groupName.startsWith('热点ETF:创新药')) return '💊';
  if (groupName.startsWith('热点ETF:AI') || groupName.startsWith('热点ETF:游戏')) return '🎮';
  if (groupName.startsWith('热点ETF')) return '🎯';
  if (groupName.startsWith('风格:AI语料') || groupName.startsWith('风格:大模型')) return '🤖';
  if (groupName.startsWith('风格:算力光模块') || groupName.startsWith('风格:光模块')) return '⚡';
  if (groupName.startsWith('风格:先进封装') || groupName.startsWith('风格:半导体') || groupName.startsWith('风格:自主算力')) return '💾';
  if (groupName.startsWith('风格:固态电池') || groupName.startsWith('风格:新材料')) return '🔋';
  if (groupName.startsWith('风格:商业航天') || groupName.startsWith('风格:卫星')) return '🚀';
  if (groupName.startsWith('风格:低空经济')) return '🚁';
  if (groupName.startsWith('风格:人形机器人') || groupName.startsWith('风格:机器人')) return '🦾';
  if (groupName.startsWith('风格:跨境电商') || groupName.startsWith('风格:IP')) return '🌐';
  if (groupName.startsWith('风格:战略贵金属') || groupName.startsWith('风格:黄金')) return '🏆';
  if (groupName.startsWith('风格:创新药')) return '💊';
  if (groupName.startsWith('风格:')) return '🔥';
  if (groupName === '化工') return '🧪';
  if (groupName === '矿业') return '⛏️';
  if (groupName === '民爆') return '💥';
  if (groupName === '造纸') return '📜';
  if (groupName === '农产品加工') return '🌾';
  if (groupName === '通用资源') return '🏗️';
  return '📁';
}

function getGroupPriority(g) {
  if (g === '自选' || g === '个人自选') return 0;
  if (g === '主要指数') return 1;
  if (g.startsWith('热点ETF:')) return 2;
  if (g.startsWith('风格:')) {
    const hotThemes = [
      '风格:并购重组与化债',
      '风格:鸿蒙与智能驾驶',
      '风格:AI语料与应用',
      '风格:算力光模块',
      '风格:先进封装与半导体',
      '风格:固态电池与新材料',
      '风格:商业航天与卫星',
      '风格:人形机器人',
      '风格:低空经济',
      '风格:自主算力芯片',
      '风格:跨境电商与IP经济',
      '风格:战略贵金属',
      '风格:创新药出海'
    ];
    const idx = hotThemes.indexOf(g);
    return idx !== -1 ? (30 + idx) : 50;
  }
  if (g === '化工') return 60;
  if (g === '矿业') return 61;
  if (g === '民爆') return 62;
  if (g === '造纸') return 63;
  if (g === '农产品加工') return 64;
  if (g === '通用资源') return 70;
  return 80;
}

window.toggleGroupFold = function(safeGName) {
  const gName = decodeURIComponent(safeGName);
  if (!state.foldedGroups) state.foldedGroups = new Set();
  if (state.foldedGroups.has(gName)) {
    state.foldedGroups.delete(gName);
  } else {
    state.foldedGroups.add(gName);
  }
  localStorage.setItem('jiankong_folded_groups', JSON.stringify(Array.from(state.foldedGroups)));
  renderMatrix();
};

const DEFAULT_PAGE_TITLE = 'A股 / 港股 / 指数 / ETF 资产实时监控系统 - Quant Radar (Jiankong)';
function updateBrowserTitleTicker() {
  if (!state.titleTickerEnabled) {
    if (document.title !== DEFAULT_PAGE_TITLE) document.title = DEFAULT_PAGE_TITLE;
    return;
  }
  if (!state.quotes || !state.quotes.length) return;
  const parts = [];
  const sh = state.quotes.find(q => q.code === '000001.SH');
  if (sh && typeof sh.pct_change === 'number') {
    const s = sh.pct_change > 0 ? '+' : '';
    parts.push(`上证 ${s}${sh.pct_change.toFixed(2)}%`);
  }
  const starred = state.quotes.filter(q => (q.group === '自选' || q.group === '个人自选') && typeof q.pct_change === 'number');
  starred.slice(0, 3).forEach(q => {
    const s = q.pct_change > 0 ? '+' : '';
    parts.push(`${q.name} ${s}${q.pct_change.toFixed(2)}%`);
  });
  document.title = parts.length ? `${parts.join(' | ')} - Quant Radar` : DEFAULT_PAGE_TITLE;
}

window.toggleWatchlistStar = async function(code) {
  try {
    const resp = await fetch(`/api/watchlist/${encodeURIComponent(code)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ toggle_watchlist: true }),
    });
    if (!resp.ok) throw new Error('操作失败');
    const res = await resp.json();
    const updated = res.data || {};
    const target = state.quotes.find(q => q.code === code);
    if (target) {
      target.group = updated.group || '自选';
      target.prev_group = updated.prev_group;
    }
    const isNowStar = (updated.group === '自选' || updated.group === '个人自选');
    showToast(`${updated.name || code} 已${isNowStar ? '置顶加入「⭐ 自选」' : `移回「${updated.group}」`}`, 'success');
    renderMatrix();
  } catch (err) {
    showToast(`切换自选失败: ${err.message}`, 'error');
  }
};

// ==========================================
// Theme Insight Logic (iwencai.com 问财标准全景洞察)
// ==========================================
async function fetchThemesSummary() {
  try {
    const resp = await fetch('/api/themes/summary');
    const res = await resp.json();
    if (res.status === 'success' && res.data) {
      state.themesRanking = res.data;
      state.themesRankingError = null;
    } else {
      // 无动态数据: 显式告知, 绝不用静态内容顶替
      state.themesRanking = null;
      state.themesRankingError = res.message || '问财热度排行数据不可用';
    }
  } catch (err) {
    console.warn('获取问财热度排行失败:', err);
    state.themesRanking = null;
    state.themesRankingError = `网络请求失败: ${err.message || err}`;
  }
  renderThemeInsight();
}

window.refreshThemeInsight = async function() {
  const btn = document.getElementById('btn-refresh-themes');
  const origText = btn ? btn.textContent : '';
  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ 正在计算最近3个交易日热度排行...';
    }
    const resp = await fetch('/api/themes/refresh', { method: 'POST' });
    const res = await resp.json();
    if (res.status === 'success' && res.data) {
      state.themesRanking = res.data;
      state.themesRankingError = null;
      renderThemeInsight();
      const win = (res.data.window && res.data.window.label) || '--';
      showToast(`🎉 已计算 ${win} 热度排行前15 (问财真实数据)`, 'success');
      await refreshData(true);
    } else {
      // 不能实现动态 → 马上提示告知, 不用旧数据/静态内容冒充
      const msg = res.message || '未知错误';
      state.themesRankingError = `刷新失败: ${msg}`;
      renderThemeInsight();
      showToast(`⚠️ 热度排行刷新失败: ${msg}`, 'error');
    }
  } catch (err) {
    console.error('刷新问财热度排行失败:', err);
    state.themesRankingError = `网络请求失败: ${err.message || err}`;
    renderThemeInsight();
    showToast('❌ 刷新网络请求异常, 热度排行未更新', 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText || '🔄 刷新指标';
    }
  }
};

function renderThemeInsight() {
  const grid = el.themeInsightGrid;
  const countTag = document.getElementById('theme-count-tag');
  if (!grid) return;

  // 动态失败: 立即显式提示, 拒绝静态顶替
  if (!state.themesRanking || !state.themesRanking.items || !state.themesRanking.items.length) {
    if (countTag) countTag.textContent = '⚠️ 数据不可用';
    grid.innerHTML = `
      <div class="theme-empty-note">
        ⚠️ 问财热点动态数据不可用: ${state.themesRankingError || '尚未获取到热度排行'}<br>
        <span class="theme-empty-hint">点击「🔄 刷新指标」实时计算最近3个交易日热度排行前15 (数据源: 同花顺问财开放平台)。不提供静态替代内容。</span>
      </div>`;
    return;
  }

  const d = state.themesRanking;
  const win = d.window || {};
  const items = d.items.slice(0, 15);
  if (countTag) countTag.textContent = `TOP ${items.length} 热度排行`;

  const cards = items.map(it => {
    const pct = it.pct_today;
    const hasPct = typeof pct === 'number';
    const pctClass = hasPct ? (pct > 0 ? 'is-up' : (pct < 0 ? 'is-down' : 'is-flat')) : '';
    const pctSign = hasPct && pct > 0 ? '+' : '';
    const heatText = typeof it.heat === 'number' ? it.heat.toLocaleString('zh-CN', { maximumFractionDigits: 1 }) : '--';
    const closeText = typeof it.close === 'number' ? it.close.toFixed(2) : '--';
    return `
      <div class="heat-rank-card is-clickable" data-board-code="${escAttr(it.code)}" data-board-name="${escAttr(it.name)}" title="点击展开头部代表公司 · 简单介绍 · 近7日走势线">
        <div class="heat-rank-head">
          <span class="heat-rank-no">#${it.rank}</span>
          <span class="heat-rank-name">${escapeHtml(it.name)}</span>
          <span class="heat-rank-code">${escapeHtml(it.code)}</span>
        </div>
        <div class="heat-rank-metrics">
          <span class="heat-rank-heat" title="来源: ${escapeHtml(d.heat_field || '板块热度')} (问财原生字段, 窗口 ${escapeHtml(win.label)})">🔥 板块热度 ${heatText}</span>
          <span class="heat-rank-pct ${pctClass}" title="问财返回字段: 涨跌幅 (当日)">${hasPct ? `${pctSign}${pct.toFixed(2)}%` : '--'}</span>
          <span class="heat-rank-close" title="问财返回字段: 收盘价 (指数点位)">${closeText}</span>
        </div>
        <div class="heat-rank-foot">
          <span class="heat-rank-open-hint">👥 头部代表公司 · 简介 · 近7日走势 ▸</span>
        </div>
      </div>`;
  }).join('');

  grid.innerHTML = `
    <div class="heat-window-bar">
      📊 数据计算区间: <strong>${escapeHtml(win.label || '--')}</strong>
      <span class="heat-window-days">(${(win.trading_days || []).length} 个交易日: ${escapeHtml((win.trading_days || []).join(' / '))})</span>
      · 生成于 ${escapeHtml(d.generated_at || '--')}
      · 全宇宙 ${escapeHtml(d.total_universe || '--')} 只按热度降序取前 ${items.length}
      <span class="heat-window-src" title="trace_id: ${escapeHtml(d.trace_id || '--')} · query: ${escapeHtml(d.query || '--')}">来源: ${escapeHtml(d.source || '同花顺问财开放平台')}</span>
    </div>
    <div class="heat-rank-list">${cards}</div>`;
}

// ==========================================
// 问财热点二级内容: 板块头部代表公司悬浮面板
// (1~3家头部公司 · 问财纳入概念原因简介 · 近7日走势线)
// ==========================================
function escAttr(s) {
  return escapeHtml(s);
}

function escHtml(s) {
  return escapeHtml(s);
}

function formatMarketCap(v) {
  if (typeof v !== 'number' || !isFinite(v)) return '--';
  if (v >= 1e12) return (v / 1e12).toFixed(2) + '万亿';
  if (v >= 1e8) return (v / 1e8).toFixed(1) + '亿';
  return v.toLocaleString('zh-CN');
}

function buildTrendSparkline(trend) {
  const closes = (trend && trend.closes) || [];
  if (closes.length < 2) return '<span class="board-trend-missing">走势有效点不足</span>';
  const w = 176, h = 44, pad = 5;
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = (max - min) || 1;
  const pts = closes.map((c, i) => {
    const x = pad + (i * (w - pad * 2)) / (closes.length - 1);
    const y = h - pad - ((c - min) / span) * (h - pad * 2);
    return [x, y];
  });
  const path = pts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const first = pts[0];
  const last = pts[pts.length - 1];
  const pct = typeof trend.pct_7d === 'number' ? trend.pct_7d : null;
  const color = pct === null ? '#64748b' : (pct >= 0 ? '#dc2626' : '#16a34a');
  return `
    <svg class="board-trend-svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="近7日走势线">
      <polyline points="${path}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" />
      <circle cx="${first[0].toFixed(1)}" cy="${first[1].toFixed(1)}" r="2" fill="#94a3b8" />
      <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="2.6" fill="${color}" />
    </svg>`;
}

function positionBoardPop() {
  const pop = el.boardLeadersPop;
  const anchor = state.boardPopAnchor;
  if (!pop || pop.style.display === 'none' || !anchor) return;
  const r = anchor.getBoundingClientRect();
  const pw = pop.offsetWidth || 560;
  const ph = pop.offsetHeight || 300;
  let top = r.bottom + 8;
  if (top + ph > window.innerHeight - 8) {
    top = Math.max(8, r.top - ph - 8);
  }
  let left = Math.min(r.left, window.innerWidth - pw - 8);
  left = Math.max(8, left);
  pop.style.top = `${Math.round(top)}px`;
  pop.style.left = `${Math.round(left)}px`;
}

function closeBoardLeadersPop() {
  const pop = el.boardLeadersPop;
  if (pop) pop.style.display = 'none';
  state.boardPopAnchor = null;
  state.boardPopCode = null;
}
window.closeBoardLeadersPop = closeBoardLeadersPop;

function renderBoardLeadersError(message) {
  const pop = el.boardLeadersPop;
  if (!pop) return;
  const body = pop.querySelector('.board-pop-body');
  if (!body) return;
  body.innerHTML = `
    <div class="board-pop-error">
      ⚠️ 头部代表公司数据不可用: ${escHtml(message)}<br>
      <span class="theme-empty-hint">不提供静态替代内容; 修复后再次点击卡片可重试。</span>
    </div>`;
  positionBoardPop();
}

function renderBoardLeaders(data) {
  const pop = el.boardLeadersPop;
  if (!pop) return;
  const body = pop.querySelector('.board-pop-body');
  if (!body || !data) return;
  const leaders = data.leaders || [];
  const rows = leaders.map(ld => {
    const pct = ld.pct_today;
    const hasPct = typeof pct === 'number';
    const pctCls = hasPct ? (pct > 0 ? 'is-up' : (pct < 0 ? 'is-down' : '')) : '';
    const pctSign = hasPct && pct > 0 ? '+' : '';
    const tags = (ld.industry || []).map(t => `<span class="leader-tag">${escHtml(t)}</span>`).join('');
    const intro = ld.intro
      ? `<div class="leader-intro" title="${escAttr(ld.intro)}">📄 ${escHtml(ld.intro)}</div>`
      : `<div class="leader-intro" style="color:#94a3b8;">📄 问财未返回该股「纳入概念原因」, 不做补写</div>`;
    let trendHtml;
    const t = ld.trend;
    if (t && t.closes && t.closes.length >= 2) {
      const pct7 = typeof t.pct_7d === 'number' ? t.pct_7d : null;
      const tCls = pct7 === null ? '' : (pct7 >= 0 ? 'is-up' : 'is-down');
      const tSign = pct7 !== null && pct7 > 0 ? '+' : '';
      const range = `${t.dates[0]} ~ ${t.dates[t.dates.length - 1]}`;
      const closesTip = (t.dates || []).map((d, i) => `${d}: ${(t.closes[i] ?? 0).toFixed(2)}`).join(' | ');
      trendHtml = `
        <div class="board-trend" title="${escAttr('近7个交易日收盘(前复权): ' + closesTip + ' · 来源: ' + (t.source || ''))}">
          ${buildTrendSparkline(t)}
          <div class="board-trend-meta">
            <span class="board-trend-range">${escHtml(range)}</span>
            <span class="board-trend-pct ${tCls}">7日区间 ${pct7 === null ? '--' : `${tSign}${pct7.toFixed(2)}%`}</span>
          </div>
        </div>`;
    } else {
      trendHtml = `<div class="board-trend-missing" title="${escAttr(ld.trend_error || '未取到走势数据')}">⚠️ 近7日走势不可用: ${escHtml(ld.trend_error || '未取到数据')}</div>`;
    }
    return `
      <div class="leader-row">
        <div class="leader-main">
          <div class="leader-head">
            <span class="leader-no">TOP${ld.rank}</span>
            <span class="leader-name">${escHtml(ld.name)}</span>
            <span class="leader-code">${escHtml(ld.code)}</span>
            <span class="leader-price">${typeof ld.price === 'number' ? '¥' + ld.price.toFixed(2) : '--'}</span>
            <span class="leader-pct ${pctCls}">${hasPct ? `${pctSign}${pct.toFixed(2)}%` : '--'}</span>
            <span class="leader-mcap" title="问财原生总市值[YYYYMMDD]列, 原值不换算误差">总市值 ${formatMarketCap(ld.market_cap)}</span>
          </div>
          <div class="leader-tags">${tags}</div>
          ${intro}
        </div>
        <div class="leader-side">${trendHtml}</div>
      </div>`;
  }).join('');

  body.innerHTML = `
    <div class="board-pop-note">
      头部代表公司口径: ${escHtml(data.selection_rule || '')}
      · 问句: <span style="font-family:var(--font-mono);">${escHtml(data.query || '')}</span>
    </div>
    ${rows}
    <div class="board-pop-foot">
      📌 来源标注: 成分股/市值/简介 = ${escHtml((data.sources && data.sources.leaders) || '')} (trace_id: ${escHtml((data.trace_id || '').slice(0, 16))}…)
      · 简介字段 = ${escHtml((data.sources && data.sources.intro) || '')}
      · 走势 = ${escHtml((data.sources && data.sources.trend) || '')}
      · 生成于 ${escHtml(data.generated_at || '--')}
      · 一切字段为真实接口原生返回, 无估算、无补值、无静态顶替
    </div>`;
  positionBoardPop();
}

function openBoardLeadersPop(card) {
  const pop = el.boardLeadersPop;
  if (!pop || !card) return;
  const code = card.dataset.boardCode || '';
  const name = card.dataset.boardName || '';
  state.boardPopAnchor = card;
  state.boardPopCode = code;
  pop.style.display = 'block';
  pop.innerHTML = `
    <div class="board-pop-head">
      <div class="board-pop-title">🔥 ${escHtml(name)}<span class="board-pop-code">${escHtml(code)}</span></div>
      <button class="close-btn" onclick="closeBoardLeadersPop()">✕</button>
    </div>
    <div class="board-pop-body">
      <div class="board-pop-loading">⏳ 正在向同花顺问财开放平台查询「${escHtml(name)}」成分股头部公司 (按总市值) 与近7日走势线...</div>
    </div>`;
  positionBoardPop();

  const cached = state.boardLeadersCache.get(code);
  if (cached) {
    renderBoardLeaders(cached);
    return;
  }
  fetch(`/api/themes/board_leaders?code=${encodeURIComponent(code)}`)
    .then(r => r.json())
    .then(res => {
      if (state.boardPopCode !== code) return;  // 面板已切换或关闭, 丢弃过期响应
      if (res && res.status === 'success' && res.data) {
        state.boardLeadersCache.set(code, res.data);
        renderBoardLeaders(res.data);
      } else {
        renderBoardLeadersError((res && res.message) || '未知错误');
      }
    })
    .catch(err => {
      if (state.boardPopCode !== code) return;
      renderBoardLeadersError(`网络请求失败: ${err.message || err}`);
    });
}
window.openBoardLeadersPop = openBoardLeadersPop;

// 悬浮面板一次性事件绑定: 卡片委托 / 点击外部收起 / 滚动缩放跟随锚点
(function initBoardLeadersPop() {
  const grid = el.themeInsightGrid;
  if (grid) {
    grid.addEventListener('click', (e) => {
      const card = e.target.closest('.heat-rank-card[data-board-code]');
      if (!card) return;
      const pop = el.boardLeadersPop;
      const isOpen = pop && pop.style.display !== 'none';
      if (isOpen && state.boardPopCode === card.dataset.boardCode) {
        closeBoardLeadersPop();  // 再次点击同一卡片 = 收起
      } else {
        openBoardLeadersPop(card);
      }
      e.stopPropagation();
    });
  }
  document.addEventListener('click', (e) => {
    const pop = el.boardLeadersPop;
    if (!pop || pop.style.display === 'none') return;
    if (e.target.closest('#board-leaders-pop')) return;
    if (e.target.closest('.heat-rank-card[data-board-code]')) return;
    closeBoardLeadersPop();
  });
  window.addEventListener('resize', positionBoardPop);
  window.addEventListener('scroll', positionBoardPop, true);
})();

function updateThemeInsightVisibility() {
  const sec = el.themeInsightSection;
  const prompt = el.themeInsightPromptBar;
  if (!sec) return;

  const isThemeFilter = state.mainFilter === 'THEMES' || 
                        state.groupFilter === 'THEMES' || 
                        (typeof state.groupFilter === 'string' && state.groupFilter.startsWith('风格:'));

  if (isThemeFilter) {
    sec.style.display = 'flex';
    if (prompt) prompt.style.display = 'none';
    if (el.btnToggleInsightExpand) el.btnToggleInsightExpand.textContent = '收起洞察 ▴';
    if (!state.themesRanking) {
      fetchThemesSummary();
    }
  } else if (state.mainFilter === 'ALL') {
    if (sec.style.display !== 'none') {
      if (prompt) prompt.style.display = 'none';
    } else {
      if (prompt) prompt.style.display = 'block';
    }
  } else {
    sec.style.display = 'none';
    if (prompt) prompt.style.display = 'none';
    closeBoardLeadersPop();
  }
}

window.toggleThemeInsight = function(forceOpen) {
  const sec = el.themeInsightSection;
  const prompt = el.themeInsightPromptBar;
  const btn = el.btnToggleInsightExpand;
  if (!sec) return;

  const isCurrentlyVisible = sec.style.display !== 'none';
  const shouldOpen = forceOpen !== undefined ? forceOpen : !isCurrentlyVisible;

  if (shouldOpen) {
    sec.style.display = 'flex';
    if (prompt) prompt.style.display = 'none';
    if (btn) btn.textContent = '收起洞察 ▴';
    if (!state.themesRanking) {
      fetchThemesSummary();
    }
  } else {
    sec.style.display = 'none';
    if (state.mainFilter === 'ALL' && prompt) prompt.style.display = 'block';
    if (btn) btn.textContent = '展开洞察 ▾';
    closeBoardLeadersPop();
  }
};

window.locateThemeGroup = function(groupName) {
  if (state.viewMode !== 'grouped') {
    state.viewMode = 'grouped';
    if (el.viewMode) {
      el.viewMode.querySelectorAll('.seg-btn').forEach(b => {
        b.classList.toggle('active', b.dataset.view === 'grouped');
      });
    }
    el.cardsContainer.style.display = 'flex';
    el.cardsContainer.className = 'cards-grouped-container';
    el.tableContainer.style.display = 'none';
    renderMatrix();
  }

  if (state.foldedGroups && state.foldedGroups.has(groupName)) {
    state.foldedGroups.delete(groupName);
    renderMatrix();
  }

  setTimeout(() => {
    const lanes = document.querySelectorAll('.group-swimlane');
    for (const lane of lanes) {
      if (lane.dataset.group === groupName) {
        lane.scrollIntoView({ behavior: 'smooth', block: 'center' });
        lane.classList.remove('highlight-pulse');
        void lane.offsetWidth;
        lane.classList.add('highlight-pulse');
        break;
      }
    }
  }, 60);
};

window.locateStockCode = function(code) {
  const card = document.querySelector(`.stock-card[data-code="${code}"]`);
  if (card) {
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.remove('highlight-pulse');
    void card.offsetWidth;
    card.classList.add('highlight-pulse');
  } else {
    openDrawer(code);
  }
};

// ==========================================
// Render Single Stock Card
// ==========================================
function renderSingleCard(stock) {
  const hasPct = typeof stock.pct_change === 'number' && !Number.isNaN(stock.pct_change);
  const pct = hasPct ? stock.pct_change : 0;
  const isUp = hasPct && pct > 0;
  const isDown = hasPct && pct < 0;
  const pillClass = isUp ? 'pill-up' : (isDown ? 'pill-down' : 'pill-flat');
  const sign = isUp ? '+' : '';
  const isAlerted = hasPct && Math.abs(pct) >= (stock.threshold || 3.0);
  const badge = getBadgeInfo(stock);
  const groupClass = getGroupTagClass(stock);
  const currency = getCurrencyPrefix(stock);
  const formattedPrice = formatPrice(stock);
  const typeCardClass = stock.asset_type === 'index' ? 'is-index' : (stock.asset_type === 'etf' ? 'is-etf' : '');

  // Calculate intraday range bar fill percentage
  const curP = (typeof stock.price === 'number' && stock.price > 0) ? stock.price : null;
  const highP = (typeof stock.high === 'number' && stock.high > 0) ? stock.high : null;
  const lowP = (typeof stock.low === 'number' && stock.low > 0) ? stock.low : null;
  let rangePct = 0;
  if (curP !== null && highP !== null && lowP !== null && highP > lowP) {
    rangePct = Math.min(100, Math.max(0, ((curP - lowP) / (highP - lowP)) * 100));
  }

  const safeCode = escapeHtml(stock.code);
  const jsCode = escapeJsArg(stock.code);
  const safeName = escapeHtml(stock.name);
  const safeGroup = escapeHtml(stock.group || '自选');

  return `
    <div class="stock-card ${typeCardClass} ${!stock.enabled ? 'is-disabled' : ''} ${isAlerted ? 'is-alerted' : ''}" 
         data-code="${safeCode}" onclick="handleCardClick(event, '${jsCode}')">
      <div class="card-top">
        <div class="stock-ident">
          <div class="stock-title-row">
            <span class="stock-name">${safeName}</span>
            <span class="${badge.className}">${badge.text}</span>
            ${getAnnSignalBadgeHtml(stock.code)}
            ${(stock.note && stock.note.trim()) ? `<span class="note-badge-mini" title="${escapeHtml(stock.note)}">📝</span>` : ''}
          </div>
          <span class="stock-code">${safeCode}</span>
        </div>
        <span class="${groupClass}" title="${safeGroup}">${safeGroup}</span>
      </div>

      <div class="card-mid">
        <div class="price-container">
          ${currency ? `<span class="currency-sym">${currency}</span>` : ''}
          <span class="main-price" style="color: ${isUp ? 'var(--c-up)' : (isDown ? 'var(--c-down)' : 'var(--text-main)')};">
            ${formattedPrice}
          </span>
          ${stock.asset_type === 'index' && formattedPrice !== '--' ? `<span class="currency-sym">点</span>` : ''}
        </div>
        <div class="change-pill ${pillClass}">
          ${hasPct ? `${sign}${pct.toFixed(2)}%` : '--'}
        </div>
      </div>

      <div class="day-range-wrapper">
        <div class="range-labels">
          <span>低: ${lowP !== null ? formatPrice({ ...stock, price: lowP }) : '--'}</span>
          <span>高: ${highP !== null ? formatPrice({ ...stock, price: highP }) : '--'}</span>
        </div>
        <div class="range-bar-track">
          <div class="range-bar-fill" style="width: ${rangePct}%; background-color: ${isUp ? 'var(--c-up)' : (isDown ? 'var(--c-down)' : 'var(--accent-blue)')};"></div>
        </div>
      </div>

      ${(stock.ma20_bias_pct !== null && stock.ma20_bias_pct !== undefined) || (stock.volatility_20d_pct !== null && stock.volatility_20d_pct !== undefined) || (stock.drawdown_1y_pct !== null && stock.drawdown_1y_pct !== undefined) ? `
      <div class="tech-signal-row" title="基于本地日K缓存客观计算 (零网络请求)">
        ${(stock.ma20_bias_pct !== null && stock.ma20_bias_pct !== undefined) ? `<span class="tech-pill ${stock.ma20_bias_pct >= 0 ? 'is-pos' : 'is-neg'}">MA20 ${stock.ma20_bias_pct >= 0 ? '+' : ''}${stock.ma20_bias_pct.toFixed(1)}%</span>` : ''}
        ${(stock.drawdown_1y_pct !== null && stock.drawdown_1y_pct !== undefined) ? `<span class="tech-pill">撤 ${stock.drawdown_1y_pct.toFixed(1)}%</span>` : ''}
        ${(stock.volatility_20d_pct !== null && stock.volatility_20d_pct !== undefined) ? `<span class="tech-pill">波 ${stock.volatility_20d_pct.toFixed(0)}%</span>` : ''}
      </div>` : ''}

      <div class="card-bottom">
        <div class="threshold-tag">
          <span class="action-chip" onclick="event.stopPropagation(); openThresholdModal('${jsCode}', ${Number(stock.threshold || 3)})" title="修改预警阈值与持仓成本">
            ⚙️ ±${Number(stock.threshold || 3)}%
          </span>
          ${(stock.pnl_pct !== null && stock.pnl_pct !== undefined) ? `<span class="pnl-badge ${stock.pnl_pct >= 0 ? 'is-up' : 'is-down'}" title="持仓成本: ${stock.cost_price}${stock.pnl_amount !== null && stock.pnl_amount !== undefined ? ' · 盈亏额: ' + stock.pnl_amount : ''}">${stock.pnl_pct >= 0 ? '+' : ''}${stock.pnl_pct.toFixed(2)}%</span>` : ''}
        </div>
        <div class="card-actions">
          <button class="action-chip star-btn ${(stock.group === '自选' || stock.group === '个人自选') ? 'is-starred' : ''}" onclick="event.stopPropagation(); toggleWatchlistStar('${jsCode}')" title="${(stock.group === '自选' || stock.group === '个人自选') ? '移出个人自选 (恢复原分组)' : '一键星标加入个人自选置顶'}">
            ${(stock.group === '自选' || stock.group === '个人自选') ? '⭐' : '☆'}
          </button>
          <button class="action-chip" onclick="event.stopPropagation(); toggleStockEnabled('${jsCode}', ${!stock.enabled})" title="${stock.enabled ? '暂停监控' : '开启监控'}">
            ${stock.enabled ? '🟢 监控' : '⏸️ 暂停'}
          </button>
          <button class="action-chip" onclick="event.stopPropagation(); openDrawer('${stock.code}')" title="查看深度详情与信披">
            📊 详情
          </button>
          <button class="action-chip danger" onclick="event.stopPropagation(); deleteStock('${stock.code}', '${stock.name}')" title="从自选池移除">
            🗑️
          </button>
        </div>
      </div>
    </div>
  `;
}

// ==========================================
// Smart In-Place DOM Patching Engine
// ==========================================
function smartUpdateMatrix() {
  const items = getFilteredAndSortedQuotes();
  if (el.filteredCount) el.filteredCount.textContent = `显示 ${items.length} 个标的`;

  const foldedArr = Array.from(state.foldedGroups || []).sort().join(',');
  const currentFingerprint = `${state.mainFilter}_${state.groupFilter}_${state.searchQuery}_${state.viewMode}_${state.sortMode}_${state.onlyHoldings}_${state.onlyAlerted}_${items.length}_${foldedArr}`;

  const hasDom = (state.viewMode === 'table')
    ? (el.tableBody && el.tableBody.children.length > 0 && !el.tableBody.querySelector('.text-dim'))
    : (el.cardsContainer && el.cardsContainer.children.length > 0 && !el.cardsContainer.querySelector('.empty-state'));

  if (hasDom && state.viewMode !== 'mini' && state.viewMode !== 'heatmap' && state.lastRenderFingerprint === currentFingerprint) {
    // 局部 In-place DOM 增量补丁更新 (零重排、无卡顿闪烁、极佳手感)
    patchDOMQuotesInPlace(items);
  } else {
    // 结构或过滤条件改变，全量重新布局
    state.lastRenderFingerprint = currentFingerprint;
    if (state.viewMode === 'table') {
      renderTable(items);
    } else if (state.viewMode === 'card') {
      renderCards(items);
    } else if (state.viewMode === 'mini') {
      renderMiniWatch(items);
    } else if (state.viewMode === 'heatmap') {
      renderHeatmap(items);
    } else {
      renderGrouped(items);
    }
    // 同步初始化旧价格基线
    items.forEach(stock => {
      state.previousPrices.set(stock.code, stock.price || 0);
    });
  }
}

function patchDOMQuotesInPlace(items) {
  if (state.viewMode === 'table') {
    patchTableQuotes(items);
  } else {
    patchCardQuotes(items);
  }
}

function patchCardQuotes(items) {
  const groupStats = new Map();

  for (const stock of items) {
    const code = stock.code;
    const curP = stock.price || 0;
    const prevP = state.previousPrices.get(code);
    const pct = stock.pct_change || 0;
    const isUp = pct > 0;
    const isDown = pct < 0;
    const pillClass = isUp ? 'pill-up' : (isDown ? 'pill-down' : 'pill-flat');
    const sign = isUp ? '+' : '';
    const isAlerted = Math.abs(pct) >= (stock.threshold || 3.0);

    const gName = stock.group || '自选';
    if (!groupStats.has(gName)) {
      groupStats.set(gName, { totalPct: 0, count: 0, alerts: 0 });
    }
    const gs = groupStats.get(gName);
    gs.totalPct += pct;
    gs.count += 1;
    if (isAlerted) gs.alerts += 1;

    const card = document.querySelector(`.stock-card[data-code="${code}"]`);
    if (!card) continue;

    // 1. 异动预警样式标记
    card.classList.toggle('is-alerted', isAlerted);

    // 2. 价格更新与高频跳动闪烁动画
    const priceEl = card.querySelector('.main-price');
    if (priceEl) {
      const formattedPrice = formatPrice(stock);
      if (priceEl.textContent.trim() !== formattedPrice) {
        priceEl.textContent = formattedPrice;
        priceEl.style.color = isUp ? 'var(--c-up)' : (isDown ? 'var(--c-down)' : 'var(--text-main)');
        if (prevP !== undefined && prevP > 0 && curP !== prevP) {
          const flashClass = curP > prevP ? 'price-flash-up' : 'price-flash-down';
          priceEl.classList.remove('price-flash-up', 'price-flash-down');
          void priceEl.offsetWidth;
          priceEl.classList.add(flashClass);
          setTimeout(() => priceEl.classList.remove(flashClass), 850);
        }
      }
    }

    // 3. 涨跌幅胶囊更新
    const pillEl = card.querySelector('.change-pill');
    if (pillEl) {
      pillEl.className = `change-pill ${pillClass}`;
      pillEl.textContent = `${sign}${pct.toFixed(2)}%`;
    }

    // 4. 日内区间滑动条更新
    const highP = stock.high || curP;
    const lowP = stock.low || curP;
    let rangePct = 50;
    if (highP > lowP) {
      rangePct = Math.min(100, Math.max(0, ((curP - lowP) / (highP - lowP)) * 100));
    }
    const rangeFill = card.querySelector('.range-bar-fill');
    if (rangeFill) {
      rangeFill.style.width = `${rangePct}%`;
      rangeFill.style.backgroundColor = isUp ? 'var(--c-up)' : (isDown ? 'var(--c-down)' : 'var(--accent-blue)');
    }
    const rangeLabels = card.querySelectorAll('.range-labels span');
    if (rangeLabels.length >= 2) {
      rangeLabels[0].textContent = `低: ${formatPrice({ ...stock, price: lowP })}`;
      rangeLabels[1].textContent = `高: ${formatPrice({ ...stock, price: highP })}`;
    }

    state.previousPrices.set(code, curP);
  }

  // 局部更新分组泳道头部统计
  if (state.viewMode === 'grouped') {
    for (const [gName, gs] of groupStats.entries()) {
      const lane = document.querySelector(`.group-swimlane[data-group="${gName}"]`);
      if (!lane) continue;
      const avgPct = gs.count ? (gs.totalPct / gs.count) : 0;
      const isUp = avgPct > 0;
      const isDown = avgPct < 0;
      const avgClass = isUp ? 'is-up' : (isDown ? 'is-down' : 'is-flat');
      const avgSign = isUp ? '+' : '';
      const avgEl = lane.querySelector('.group-avg-tag');
      if (avgEl) {
        avgEl.className = `group-avg-tag ${avgClass}`;
        avgEl.textContent = `板块均幅: ${avgSign}${avgPct.toFixed(2)}%`;
      }
    }
  }
}

function patchTableQuotes(items) {
  for (const stock of items) {
    const code = stock.code;
    const curP = stock.price || 0;
    const prevP = state.previousPrices.get(code);
    const pct = stock.pct_change || 0;
    const isUp = pct > 0;
    const isDown = pct < 0;
    const colorStyle = isUp ? 'var(--c-up)' : (isDown ? 'var(--c-down)' : 'var(--text-main)');
    const sign = isUp ? '+' : '';

    const tr = document.querySelector(`#table-body tr[data-code="${code}"]`);
    if (!tr) continue;

    const cells = tr.querySelectorAll('td');
    if (cells.length >= 8) {
      const priceSpan = cells[4].querySelector('span');
      if (priceSpan) {
        const currency = getCurrencyPrefix(stock);
        const formattedPrice = formatPrice(stock);
        priceSpan.textContent = `${currency}${formattedPrice}`;
        priceSpan.style.color = colorStyle;
        if (prevP !== undefined && prevP > 0 && curP !== prevP) {
          const flashClass = curP > prevP ? 'price-flash-up' : 'price-flash-down';
          priceSpan.classList.remove('price-flash-up', 'price-flash-down');
          void priceSpan.offsetWidth;
          priceSpan.classList.add(flashClass);
          setTimeout(() => priceSpan.classList.remove(flashClass), 850);
        }
      }
      const pctSpan = cells[5].querySelector('span');
      if (pctSpan) {
        pctSpan.textContent = `${sign}${pct.toFixed(2)}%`;
        pctSpan.style.color = colorStyle;
      }
      if (cells[6]) cells[6].textContent = formatPrice({ ...stock, price: stock.high || curP });
      if (cells[7]) cells[7].textContent = formatPrice({ ...stock, price: stock.low || curP });
    }
    state.previousPrices.set(code, curP);
  }
}

// ==========================================
// Render Watchlist Matrix (Router)
// ==========================================
function renderMatrix() {
  state.lastRenderFingerprint = ''; // 强制重新计算与重排
  smartUpdateMatrix();
}

// 1. Grouped Swimlane View (同类型/板块归并整排陈列)
function renderGrouped(items) {
  const container = el.cardsContainer;
  if (!container) return;

  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state" style="padding: 60px 20px;">
        <span class="empty-icon">🔍</span>
        <p>未找到符合筛选条件的监控标的</p>
      </div>
    `;
    return;
  }

  // Group items by item.group
  const groupMap = new Map();
  items.forEach(item => {
    const g = item.group || '自选';
    if (!groupMap.has(g)) {
      groupMap.set(g, []);
    }
    groupMap.get(g).push(item);
  });

  // Sort groups: 个人自选 -> 主要指数 -> 热点ETF -> 风格题材 -> 基础盘行业
  const sortedGroupNames = Array.from(groupMap.keys()).sort((a, b) => {
    const pA = getGroupPriority(a);
    const pB = getGroupPriority(b);
    if (pA !== pB) return pA - pB;
    return a.localeCompare(b, 'zh-Hans-CN');
  });

  container.innerHTML = sortedGroupNames.map(gName => {
    const gItems = groupMap.get(gName);
    const icon = getGroupIcon(gName);
    const isTheme = gName.startsWith('风格:');
    const isIndex = gName === '主要指数';
    const isEtf = gName.startsWith('热点ETF:');
    
    let groupTypeClass = '';
    if (isTheme) groupTypeClass = 'is-theme-group';
    else if (isIndex) groupTypeClass = 'is-index-group';
    else if (isEtf) groupTypeClass = 'is-etf-group';

    // Calculate group average change % (exclude suspended/invalid quotes)
    const validItems = gItems.filter(cur => typeof cur.price === 'number' && cur.price > 0 && typeof cur.pct_change === 'number' && !Number.isNaN(cur.pct_change));
    const totalPct = validItems.reduce((acc, cur) => acc + cur.pct_change, 0);
    const hasAvg = validItems.length > 0;
    const avgPct = hasAvg ? (totalPct / validItems.length) : 0;
    const isUp = hasAvg && avgPct > 0;
    const isDown = hasAvg && avgPct < 0;
    const avgClass = isUp ? 'is-up' : (isDown ? 'is-down' : 'is-flat');
    const avgSign = isUp ? '+' : '';

    // Alert count in this group
    const alertCount = gItems.filter(s => Math.abs(s.pct_change || 0) >= (s.threshold || 3.0)).length;
    const isFolded = state.foldedGroups && state.foldedGroups.has(gName);
    const safeGName = encodeURIComponent(gName);
    const escGName = escapeHtml(gName);
    const avgLabel = isIndex ? '指数均值' : '板块均幅';

    return `
      <div class="group-swimlane ${groupTypeClass}" data-group="${escGName}">
        <div class="group-swimlane-header" onclick="toggleGroupFold('${safeGName}')" style="cursor: pointer;" title="点击折叠/展开本组">
          <div class="group-header-left">
            <span class="group-icon">${icon}</span>
            <span class="group-name-title">${escGName}</span>
            <span class="group-count-badge">${gItems.length} 只标的</span>
            <span class="group-avg-tag ${avgClass}">
              ${avgLabel}: ${hasAvg ? `${avgSign}${avgPct.toFixed(2)}%` : '--'}
            </span>
          </div>
          <div class="group-header-right">
            ${alertCount > 0 ? `<span class="group-alert-pill">🚨 ${alertCount} 只异动</span>` : ''}
            <button class="group-fold-btn" onclick="event.stopPropagation(); toggleGroupFold('${safeGName}')">
              ${isFolded ? '展开 ▾' : '收起 ▴'}
            </button>
          </div>
        </div>
        <div class="group-cards-row" style="${isFolded ? 'display: none;' : ''}">
          ${gItems.map(renderSingleCard).join('')}
        </div>
      </div>
    `;
  }).join('');
}

// 2. Continuous Flat Grid View
function renderCards(items) {
  const container = el.cardsContainer;
  if (!container) return;

  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state" style="grid-column: 1 / -1; padding: 60px 20px;">
        <span class="empty-icon">🔍</span>
        <p>未找到符合筛选条件的监控标的</p>
      </div>
    `;
    return;
  }

  container.innerHTML = items.map(renderSingleCard).join('');
}

// 3. Mini Watch View (极简高密度盯盘视图 + 持仓盈亏)
function renderMiniWatch(items) {
  const container = el.cardsContainer;
  if (!container) return;
  if (!items.length) {
    container.innerHTML = `
      <div class="empty-state" style="padding: 60px 20px;">
        <span class="empty-icon">🔍</span>
        <p>未找到符合筛选条件的监控标的</p>
      </div>
    `;
    return;
  }
  const rowsHtml = items.map(stock => {
    const hasPct = typeof stock.pct_change === 'number' && !Number.isNaN(stock.pct_change);
    const pct = hasPct ? stock.pct_change : 0;
    const isUp = hasPct && pct > 0;
    const isDown = hasPct && pct < 0;
    const pillClass = isUp ? 'pill-up' : (isDown ? 'pill-down' : 'pill-flat');
    const colorStyle = isUp ? 'color:var(--c-up);' : (isDown ? 'color:var(--c-down);' : 'color:var(--text-main);');
    const sign = isUp ? '+' : '';
    const hasPnl = stock.pnl_pct !== null && stock.pnl_pct !== undefined;
    const pnlHtml = hasPnl
      ? `<span class="pnl-badge ${stock.pnl_pct >= 0 ? 'is-up' : 'is-down'}" title="持仓成本: ${stock.cost_price}${stock.pnl_amount !== null && stock.pnl_amount !== undefined ? ' · 盈亏额: ' + stock.pnl_amount : ''}">盈 ${stock.pnl_pct >= 0 ? '+' : ''}${stock.pnl_pct.toFixed(1)}%</span>`
      : '';
    return `
      <div class="mini-watch-row" onclick="openDrawer('${escapeJsArg(stock.code)}')">
        <div class="mini-watch-left">
          <span class="mini-watch-name">${escapeHtml(stock.name)}</span>
          <span class="mini-watch-code">${escapeHtml(stock.code)}</span>
        </div>
        <div class="mini-watch-right">
          ${pnlHtml}
          <span class="mini-watch-price" style="${colorStyle}">${escapeHtml(formatPrice(stock))}</span>
          <span class="mini-watch-pct ${pillClass}">${hasPct ? `${sign}${pct.toFixed(2)}%` : '--'}</span>
          <span class="action-chip" onclick="event.stopPropagation(); openThresholdModal('${escapeJsArg(stock.code)}', ${Number(stock.threshold || 3)})" title="设置预警与持仓成本">⚙️</span>
        </div>
      </div>
    `;
  }).join('');
  container.innerHTML = `<div class="mini-watch-grid">${rowsHtml}</div>`;
}

// Table View
function renderTable(items) {
  const tbody = el.tableBody;
  if (!tbody) return;

  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="text-center" style="padding: 40px; color: var(--text-dim);">无匹配数据</td></tr>`;
    return;
  }

  tbody.innerHTML = items.map(stock => {
    const hasPct = typeof stock.pct_change === 'number' && !Number.isNaN(stock.pct_change);
    const pct = hasPct ? stock.pct_change : 0;
    const isUp = hasPct && pct > 0;
    const isDown = hasPct && pct < 0;
    const colorStyle = isUp ? 'color: var(--c-up);' : (isDown ? 'color: var(--c-down);' : 'color: var(--text-main);');
    const sign = isUp ? '+' : '';
    const badge = getBadgeInfo(stock);
    const currency = getCurrencyPrefix(stock);
    const formattedPrice = formatPrice(stock);
    const formattedHigh = (typeof stock.high === 'number' && stock.high > 0) ? formatPrice({ ...stock, price: stock.high }) : '--';
    const formattedLow = (typeof stock.low === 'number' && stock.low > 0) ? formatPrice({ ...stock, price: stock.low }) : '--';

    return `
      <tr class="${!stock.enabled ? 'is-disabled' : ''}" data-code="${escapeHtml(stock.code)}" onclick="handleCardClick(event, '${escapeJsArg(stock.code)}')" style="cursor: pointer;">
        <td><strong class="stock-code" style="color:var(--text-main);">${escapeHtml(stock.code)}</strong></td>
        <td><strong>${escapeHtml(stock.name)}</strong>${(stock.note && stock.note.trim()) ? `<span class="note-badge-mini" title="${escapeHtml(stock.note)}">📝</span>` : ''}</td>
        <td><span class="${badge.className}">${escapeHtml(badge.text)}</span></td>
        <td><span class="${getGroupTagClass(stock)}">${escapeHtml(stock.group || '自选')}</span></td>
        <td class="text-right"><span style="font-family: var(--font-mono); font-weight:700; ${colorStyle}">${currency}${formattedPrice}</span></td>
        <td class="text-right"><span style="font-family: var(--font-mono); font-weight:700; ${colorStyle}">${sign}${pct.toFixed(2)}%</span></td>
        <td class="text-right" style="font-family: var(--font-mono);">${formattedHigh}</td>
        <td class="text-right" style="font-family: var(--font-mono);">${formattedLow}</td>
        <td class="text-center">
          <span class="action-chip" onclick="event.stopPropagation(); openThresholdModal('${stock.code}', ${stock.threshold})">±${stock.threshold}%</span>
        </td>
        <td class="text-center">
          <button class="action-chip" onclick="event.stopPropagation(); toggleStockEnabled('${stock.code}', ${!stock.enabled})">
            ${stock.enabled ? '🟢 监控中' : '⏸️ 已暂停'}
          </button>
        </td>
        <td class="text-center">
          <button class="action-chip star-btn ${(stock.group === '自选' || stock.group === '个人自选') ? 'is-starred' : ''}" onclick="event.stopPropagation(); toggleWatchlistStar('${escapeJsArg(stock.code)}')" title="一键切换个人自选" style="margin-right:4px;">${(stock.group === '自选' || stock.group === '个人自选') ? '⭐' : '☆'}</button>
          <button class="action-chip danger" onclick="event.stopPropagation(); deleteStock('${stock.code}', '${stock.name}')" title="删除">🗑️</button>
        </td>
      </tr>
    `;
  }).join('');
}

// Card Click Handler
function handleCardClick(e, code) {
  // If clicked inside an interactive button, do not open drawer
  if (e.target.closest('button') || e.target.closest('.action-chip')) return;
  openDrawer(code);
}

// ==========================================
// Right Intel Panel Renders
// ==========================================
function renderAlerts() {
  const container = el.alertsList;
  if (!container) return;

  if (!state.alerts.length) {
    container.innerHTML = `
      <div class="empty-state">
        <span class="empty-icon">🛡️</span>
        <p>暂无新触发的盘中异动警报</p>
      </div>
    `;
    return;
  }

  // 检测新预警并触发声音/桌面通知
  if (state.lastAlertIds.size > 0) {
    const brandNew = state.alerts.filter(a => a.id && !state.lastAlertIds.has(a.id));
    if (brandNew.length > 0) {
      playAlertNotification(brandNew[0]);
    }
  }
  state.alerts.forEach(a => { if (a.id) state.lastAlertIds.add(a.id); });

  container.innerHTML = state.alerts.map(a => {
    const isUrgent = a.level === 'URGENT';
    const tagClass = isUrgent ? 'feed-tag tag-urgent' : 'feed-tag tag-alert';
    const isUp = a.type === 'SURGE';
    const icon = isUp ? '🚀' : '📉';

    const attrSummary = a.attribution && a.attribution.summary ? a.attribution.summary : '';
    return `
      <div class="feed-card" onclick="openDrawer('${escapeJsArg(a.code)}')" style="cursor: pointer;">
        <div class="feed-top">
          <span class="${tagClass}">${escapeHtml(a.level)}</span>
          <span class="feed-time">🕒 ${escapeHtml(a.time)}</span>
        </div>
        <div class="feed-title">${icon} ${escapeHtml(a.name)} (${escapeHtml(a.code)})</div>
        <div class="feed-body">${escapeHtml(a.message)}</div>
        ${attrSummary ? `<div class="alert-attr-tag">🔍 ${escapeHtml(attrSummary)}</div>` : ''}
      </div>
    `;
  }).join('');
}

function renderAnnouncements() {
  const container = el.announcementsList;
  if (!container) return;

  if (!state.announcements.length) {
    container.innerHTML = `
      <div class="empty-state">
        <span class="empty-icon">📑</span>
        <p>今日监控池标的暂无法定信披公告</p>
      </div>
    `;
    return;
  }

  container.innerHTML = state.announcements.map(ann => {
    const href = safeUrl(ann.url);
    return `
      <div class="feed-card" onclick="openDrawer('${escapeJsArg(ann.code)}')" style="cursor: pointer;">
        <div class="feed-top">
          <span class="feed-tag tag-info">巨潮官方信披</span>
          <span class="feed-time">📅 ${escapeHtml(ann.time)}</span>
        </div>
        <div class="feed-title">${escapeHtml(ann.name)} (${escapeHtml(ann.code)})</div>
        <div class="feed-body">${escapeHtml(ann.title)}</div>
        ${href ? `<a href="${href}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation();" class="feed-link">📄 下载查看公告原文 (PDF) &rarr;</a>` : ''}
      </div>
    `;
  }).join('');
}

window.switchNewsFilter = function(filter) {
  state.newsFilter = filter;
  if (el.btnNewsAll && el.btnNewsHits) {
    if (filter === 'all') {
      el.btnNewsAll.classList.add('active');
      el.btnNewsHits.classList.remove('active');
    } else {
      el.btnNewsAll.classList.remove('active');
      el.btnNewsHits.classList.add('active');
    }
  }
  renderNews();
};

function renderNews() {
  const container = el.newsList;
  if (!container) return;

  const allItems = state.news || [];
  const hitItems = allItems.filter(n => n.is_hit);
  const totalCount = allItems.length;
  const hitCount = hitItems.length;

  if (el.newsCountAll) el.newsCountAll.textContent = totalCount;
  if (el.newsCountHits) el.newsCountHits.textContent = hitCount;
  if (el.badgeNews) {
    el.badgeNews.textContent = hitCount > 0 ? `${totalCount} (🎯${hitCount})` : totalCount;
  }

  const itemsToRender = state.newsFilter === 'hits' ? hitItems : allItems;

  if (!itemsToRender.length) {
    if (state.newsFilter === 'hits') {
      container.innerHTML = `
        <div class="empty-state" style="padding: 40px 16px;">
          <span class="empty-icon">🎯</span>
          <p style="font-weight: 600; color: var(--text-main);">当前 7x24 电报流中暂无直接提及自选标的</p>
          <p style="font-size: 11px; color: var(--text-dim); margin-top: 4px; line-height: 1.6;">
            已为您保持高频轮询监听（已扫描 ${totalCount} 条电报）<br>
            可点击下方按钮切换查看全市场宏观政策与行业动态。
          </p>
          <button class="action-chip" onclick="switchNewsFilter('all')" style="margin-top: 12px; font-size: 11px; padding: 4px 12px;">
            查看全部电报 (${totalCount})
          </button>
        </div>
      `;
    } else {
      container.innerHTML = `
        <div class="empty-state">
          <span class="empty-icon">⚡</span>
          <p>正在获取全网 7x24 实时电报流...</p>
        </div>
      `;
    }
    return;
  }

  container.innerHTML = itemsToRender.map(n => {
    const isHit = n.is_hit && n.matched_stocks && n.matched_stocks.length;
    const firstStock = isHit ? n.matched_stocks[0] : null;
    const cardClass = isHit ? 'feed-card is-hit' : 'feed-card';
    const clickAttr = firstStock ? `onclick="openDrawer('${escapeJsArg(firstStock.code)}')" style="cursor: pointer;"` : '';

    const hitTags = isHit ? n.matched_stocks.map(s => `
      <span class="feed-hit-tag" onclick="event.stopPropagation(); openDrawer('${escapeJsArg(s.code)}')" title="点击查看 ${escapeHtml(s.name)} 详情">
        🎯 命中自选: ${escapeHtml(s.name)} (${escapeHtml(s.code)})
      </span>
    `).join(' ') : `<span class="feed-tag tag-info">7x24快讯</span>`;

    const starsCount = Math.min(5, Math.max(0, Number(n.impact_stars || (isHit ? 4 : 2))));
    const starsHtml = `<span class="news-stars-badge" title="AIHOT 影响度评级: ${starsCount}星">${'★'.repeat(starsCount)}${'☆'.repeat(5 - starsCount)}</span>`;
    const chainHtml = n.chain_path ? `<div class="news-chain-tag" title="产业链传导链条">⛓️ ${escapeHtml(n.chain_path)}</div>` : '';

    return `
      <div class="${cardClass}" ${clickAttr}>
        <div class="feed-top">
          <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center;">
            ${starsHtml}
            ${hitTags}
          </div>
          <span class="feed-time">⚡ ${escapeHtml(n.datetime || n.time)}</span>
        </div>
        ${n.title ? `<div class="feed-title">${escapeHtml(n.title)}</div>` : ''}
        <div class="feed-body">${escapeHtml(n.body || n.content)}</div>
        ${chainHtml}
      </div>
    `;
  }).join('');
}

// ==========================================
// Stock Operations (Toggle, Edit, Delete)
// ==========================================
window.toggleStockEnabled = async function(code, enabled) {
  try {
    await apiRequest(`/api/watchlist/${encodeURIComponent(code)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: Boolean(enabled) })
    });
    const target = state.quotes.find(q => q.code === code);
    if (target) target.enabled = enabled;
    renderMatrix();
    showToast(`标的 [${code}] 已${enabled ? '恢复' : '暂停'}监控`, 'info');
  } catch (err) {
    showToast('操作失败: ' + err.message, 'error');
  }
};

// Note: window.openThresholdModal and window.openDrawer are directly bound at definition

window.deleteStock = async function(code, name) {
  if (!confirm(`确定要从监控池中移除 [${code}] ${name} 吗？`)) return;
  try {
    const resp = await fetch(`/api/watchlist/${encodeURIComponent(code)}`, { method: 'DELETE' });
    if (resp.ok) {
      state.quotes = state.quotes.filter(q => q.code !== code);
      renderMatrix();
      await refreshData();
      showToast(`已成功移除 [${code}] ${name}`, 'success');
    } else {
      showToast('移除失败', 'error');
    }
  } catch (err) {
    showToast('删除异常: ' + err.message, 'error');
  }
};

// ========================================================
// AIHOT 行业信息独立栏目控制器 (Industry Intelligence)
// ========================================================
state.industry = {
  category: 'ALL',
  minScore: 0,
  searchQuery: '',
  news: [],
  daily: null,
  sources: [],
  isLoading: false,
  hasLoaded: false
};

function initIndustryModule() {
  const tabsContainer = document.getElementById('main-nav-tabs');
  const viewMarket = document.getElementById('view-market');
  const viewIndustry = document.getElementById('view-industry');
  const btnRefreshInd = document.getElementById('btn-refresh-industry');
  const catFilter = document.getElementById('industry-category-filter');
  const scoreFilter = document.getElementById('industry-score-filter');
  const searchInput = document.getElementById('industry-search-input');
  const searchClear = document.getElementById('industry-search-clear');

  // 1. 一级主栏目切换 (资产监控 vs 行业信息)
  if (tabsContainer) {
    tabsContainer.addEventListener('click', (e) => {
      const btn = e.target.closest('.nav-tab-btn');
      if (!btn) return;
      tabsContainer.querySelectorAll('.nav-tab-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');

      const targetTab = btn.dataset.tab;
      if (targetTab === 'industry') {
        if (viewMarket) viewMarket.style.display = 'none';
        if (viewIndustry) viewIndustry.style.display = 'flex';
        if (!state.industry.hasLoaded) {
          loadIndustryData();
        }
      } else {
        if (viewIndustry) viewIndustry.style.display = 'none';
        if (viewMarket) viewMarket.style.display = 'flex';
      }
    });
  }

  // 2. 行业分类筛选按钮
  if (catFilter) {
    catFilter.addEventListener('click', (e) => {
      const btn = e.target.closest('.seg-btn');
      if (!btn) return;
      catFilter.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.industry.category = btn.dataset.indCat || 'ALL';
      renderIndustryFeed();
    });
  }

  // 3. 最低评分筛选
  if (scoreFilter) {
    scoreFilter.addEventListener('click', (e) => {
      const btn = e.target.closest('.seg-btn');
      if (!btn) return;
      scoreFilter.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.industry.minScore = parseFloat(btn.dataset.minScore || '0');
      renderIndustryFeed();
    });
  }

  // 4. 行业搜索输入框
  if (searchInput) {
    const debouncedIndSearch = debounce(() => {
      renderIndustryFeed();
    }, 120);

    searchInput.addEventListener('input', (e) => {
      state.industry.searchQuery = e.target.value.trim().toLowerCase();
      if (searchClear) searchClear.style.display = state.industry.searchQuery ? 'flex' : 'none';
      debouncedIndSearch();
    });
  }

  if (searchClear && searchInput) {
    searchClear.addEventListener('click', () => {
      searchInput.value = '';
      state.industry.searchQuery = '';
      searchClear.style.display = 'none';
      renderIndustryFeed();
      searchInput.focus();
    });
  }

  // 5. 手动重新评估按钮
  // 5. 手动全域扫描与重新评估按钮
  if (btnRefreshInd) {
    btnRefreshInd.addEventListener('click', async () => {
      btnRefreshInd.disabled = true;
      btnRefreshInd.innerHTML = '<span>⏳</span> 全域真实扫描中...';
      try {
        const resp = await fetch('/api/industry/refresh', { method: 'POST' });
        if (!resp.ok) {
          const errText = await resp.text();
          throw new Error(`服务暂未就绪或未重启 (HTTP ${resp.status}): ${errText.slice(0, 80)}`);
        }
        const res = await resp.json();
        if (res.status === 'success') {
          showToast(res.message || '全域权威信源扫描完成', 'success');
          await loadIndustryData();
        } else {
          showToast(res.message || '全域扫描完成，暂无新变动', 'warning');
        }
      } catch (err) {
        showToast('评估请求异常: ' + err.message, 'error');
      } finally {
        btnRefreshInd.disabled = false;
        btnRefreshInd.innerHTML = '<span>🔄</span> 重新评估';
      }
    });
  }
}

// 加载行业信息数据 (支持实时 API 与本地静态快照无缝降级)
async function loadIndustryData() {
  state.industry.isLoading = true;
  const feedList = document.getElementById('industry-feed-list');
  
  try {
    let usedFallback = false;
    const fetchWithFallback = async (apiUrl, fallbackUrl) => {
      try {
        const resp = await fetch(apiUrl);
        if (resp.ok) {
          const res = await resp.json();
          if (res && res.status === 'success') return res.data;
          if (Array.isArray(res)) return res;
        }
      } catch (e) {
        console.warn(`接口 [${apiUrl}] 暂未响应，启用本地静态快照:`, e);
      }
      usedFallback = true;
      // 回退到静态快照
      const fbResp = await fetch(fallbackUrl);
      if (fbResp.ok) {
        return await fbResp.json();
      }
      throw new Error(`无法获取数据: ${apiUrl} 与 ${fallbackUrl} 均不可达`);
    };

    const [newsData, dailyData, sourcesData] = await Promise.all([
      fetchWithFallback('/api/industry/news?limit=100', '/industry_news.json'),
      fetchWithFallback('/api/industry/daily', '/industry_daily.json'),
      fetchWithFallback('/api/industry/sources', '/industry_sources.json')
    ]);

    if (el.industryStaleBanner) {
      if (usedFallback) {
        const snapDate = (dailyData && dailyData.date) || '历史离线快照';
        el.industryStaleBanner.textContent = `⚠️ 实时情报接口未连接，当前展示本地静态历史快照 (${snapDate})，非今日实时资讯`;
        el.industryStaleBanner.style.display = 'block';
      } else {
        el.industryStaleBanner.style.display = 'none';
      }
    }

    state.industry.news = newsData || [];
    state.industry.daily = dailyData || null;
    state.industry.sources = sourcesData || [];
    state.industry.hasLoaded = true;

    updateIndustryHeader();
    renderIndustryFeed();
    renderDailyBriefs();
    renderSourcesRadar();
  } catch (err) {
    console.error('加载 AIHOT 行业信息异常:', err);
    if (feedList) {
      feedList.innerHTML = `
        <div class="empty-state" style="padding: 40px 20px;">
          <span class="empty-icon">⚠️</span>
          <p style="font-weight: 700; color: #dc2626;">情报流加载异常: ${err.message}</p>
          <button class="btn btn-secondary" onclick="loadIndustryData()" style="margin-top: 12px; height: 30px; font-size: 11px;">🔄 点击重试</button>
        </div>
      `;
    }
    showToast('加载行业信息异常: ' + err.message, 'error');
  } finally {
    state.industry.isLoading = false;
  }
}

// 更新顶部 Banner 指引与统计指标
function updateIndustryHeader() {
  const daily = state.industry.daily;
  const leadSummary = document.getElementById('industry-lead-summary');
  const lastUpdate = document.getElementById('industry-last-update');
  const statTotal = document.getElementById('ind-stat-total');
  const statHigh = document.getElementById('ind-stat-high');
  const statSources = document.getElementById('ind-stat-sources');

  if (daily) {
    if (leadSummary && daily.lead_summary) {
      leadSummary.textContent = daily.lead_summary;
    }
    if (lastUpdate && daily.generated_at) {
      lastUpdate.textContent = '更新时间: ' + daily.generated_at;
    }
    if (statHigh && daily.high_value_count !== undefined) {
      statHigh.textContent = daily.high_value_count;
    }
  }

  if (statTotal) statTotal.textContent = state.industry.news.length;
  if (statSources) statSources.textContent = state.industry.sources.length || 19;
  updateCategoryCountBadges();
}

// 动态更新各板块分类按钮后的情报数量 (名称后只显示当日抓取到的信息数量)
function updateCategoryCountBadges() {
  const allNews = state.industry.news || [];
  
  // 统计全部
  const elAll = document.getElementById('ind-count-ALL');
  if (elAll) elAll.textContent = `(${allNews.length})`;

  // 统计各细分板块
  const countMap = {};
  allNews.forEach(n => {
    const cat = n.category;
    if (cat) {
      countMap[cat] = (countMap[cat] || 0) + 1;
    }
  });

  // 更新所有按钮的数字角标
  const filterBtns = document.querySelectorAll('#industry-category-filter .seg-btn');
  filterBtns.forEach(btn => {
    const cat = btn.getAttribute('data-ind-cat');
    if (!cat || cat === 'ALL') return;
    const badge = btn.querySelector('.cat-count-pill') || document.getElementById(`ind-count-${cat}`);
    const count = countMap[cat] || 0;
    if (badge) {
      badge.textContent = `(${count})`;
    }
  });
}

// 渲染左侧情报卡片瀑布流
function renderIndustryFeed() {
  const container = document.getElementById('industry-feed-list');
  if (!container) return;

  let items = [...(state.industry.news || [])];

  // 分类过滤
  if (state.industry.category && state.industry.category !== 'ALL') {
    items = items.filter(n => n.category === state.industry.category);
  }

  // 最低打分过滤
  if (state.industry.minScore > 0) {
    items = items.filter(n => (n.total_score || 0) >= state.industry.minScore);
  }

  // 搜索关键字过滤
  if (state.industry.searchQuery) {
    const q = state.industry.searchQuery;
    items = items.filter(n => 
      (n.title && n.title.toLowerCase().includes(q)) ||
      (n.content && n.content.toLowerCase().includes(q)) ||
      (n.category && n.category.toLowerCase().includes(q)) ||
      (n.matched_stocks && n.matched_stocks.some(s => s.name.toLowerCase().includes(q) || s.code.toLowerCase().includes(q)))
    );
  }

  if (!items.length) {
    const srcCount = (state.industry.sources || []).length || 25;
    container.innerHTML = `
      <div class="empty-state" style="padding: 48px 20px; text-align: center;">
        <span class="empty-icon" style="font-size: 32px;">📡</span>
        <p style="font-weight: 700; color: #1e293b; margin-top: 10px; font-size: 14px;">快讯聚合监听中（覆盖 ${srcCount} 个行业机构识别规则）</p>
        <p style="font-size: 12px; color: #64748b; margin-top: 6px; line-height: 1.6; max-width: 480px; margin-left: auto; margin-right: auto;">
          <strong>【严格保真原则生效】</strong>：当前筛选条件下暂无命中情报，系统坚决不凭空编造虚构数据。<br>
          系统正以 <strong>每 3 分钟/次</strong> 周期持续扫描东财/新浪快讯流，您亦可点击右上角 <strong>【🔄 重新评估】</strong> 发起即时刷新。
        </p>
      </div>
    `;
    return;
  }

  // ========================================================
  // 核心置顶规则 (用户指定绝对优先级)：
  // 在全部板块 (ALL) 视图下，确保：
  // 1. 化工类情报永远排在第 1 位
  // 2. 有色金属类情报永远排在第 2 位
  // 3. 战略贵金属类情报永远排在第 3 位
  // 4. 民用爆炸与工程 (民爆) 永远排在第 4 位
  // 【重要】：不显示排名 1、2、3，纯粹显示板块聚焦徽章；
  // 其余所有情报严格按热度评分 (total_score) 倒序往后依次排列！
  // ========================================================
  if (state.industry.category === 'ALL' && !state.industry.searchQuery) {
    const isChem = (cat) => cat === '化工' || (cat && cat.includes('化工'));
    const isNonferrous = (cat) => cat === '有色金属' || cat === '有色' || (cat && cat.includes('有色'));
    const isPrecious = (cat) => cat === '战略贵金属' || cat === '贵金属' || (cat && cat.includes('贵金属'));
    const isBlasting = (cat) => cat === '民用爆炸与工程' || cat === '民爆' || (cat && cat.includes('民爆')) || (cat && cat.includes('爆破'));

    const chemItems = items.filter(n => isChem(n.category));
    const nonferrousItems = items.filter(n => isNonferrous(n.category));
    const preciousItems = items.filter(n => isPrecious(n.category));
    const blastingItems = items.filter(n => isBlasting(n.category));

    chemItems.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));
    nonferrousItems.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));
    preciousItems.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));
    blastingItems.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));

    const topFixed = [];
    const pinnedTitles = new Set();

    // 固定第 1 位：化工 (不显示排名数字)
    if (chemItems.length) {
      const c1 = { ...chemItems[0], is_pinned: true, pinned_badge: '📌 核心板块 · 化工' };
      topFixed.push(c1);
      pinnedTitles.add(c1.title);
    }
    // 固定第 2 位：有色 (不显示排名数字)
    if (nonferrousItems.length) {
      const n1 = { ...nonferrousItems[0], is_pinned: true, pinned_badge: '📌 核心板块 · 有色' };
      topFixed.push(n1);
      pinnedTitles.add(n1.title);
    }
    // 固定第 3 位：贵金属 (不显示排名数字)
    if (preciousItems.length) {
      const p1 = { ...preciousItems[0], is_pinned: true, pinned_badge: '📌 核心板块 · 贵金属' };
      topFixed.push(p1);
      pinnedTitles.add(p1.title);
    }
    // 固定第 4 位：民爆 (不显示排名数字)
    if (blastingItems.length) {
      const b1 = { ...blastingItems[0], is_pinned: true, pinned_badge: '📌 核心板块 · 民爆' };
      topFixed.push(b1);
      pinnedTitles.add(b1.title);
    }

    // 其余所有情报按热度打分倒序排列
    const remaining = items.filter(n => !pinnedTitles.has(n.title));
    remaining.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));
    items = [...topFixed, ...remaining];
  } else {
    items.sort((a, b) => (b.total_score || 0) - (a.total_score || 0));
  }

  container.innerHTML = items.map(n => {
    const hasScore = typeof n.total_score === 'number' && !Number.isNaN(n.total_score);
    const isHot = n.is_hot || (hasScore && n.total_score >= 8.5);
    const scoreVal = hasScore ? n.total_score.toFixed(1) : '--';
    const scoreClass = (hasScore && n.total_score >= 8.5) ? 'score-high' : 'score-medium';
    const sourceIcon = n.source_type === 'wechat_official' ? '🟢' : 
                      (n.source_type === 'gov_official' ? '🏛️' : 
                      (n.source_type === 'association' ? '📑' : 
                      (n.source_type === 'market_quote' ? '📊' : '⚡')));

    // 置顶徽章 (前四位固定：化工、有色、贵金属、民爆，不显示任何排名数字)
    const pinnedHtml = n.is_pinned && n.pinned_badge ? `
      <span class="pinned-badge" style="background:#fef3c7; color:#b45309; border:1px solid #fde68a; font-weight:800; font-size:10.5px; padding:2px 7px; border-radius:4px; letter-spacing:0.3px;">
        ${n.pinned_badge}
      </span>
    ` : '';

    // 来源公号特别标签样式
    const isWechat = n.source_type === 'wechat_official';
    const authTagStyle = isWechat ? 'background:#ecfdf5; color:#065f46; border-color:#a7f3d0; font-weight:700;' : '';

    // 关联标的胶囊
    const matchedStocksHtml = (n.matched_stocks && n.matched_stocks.length) ? `
      <div class="card-matched-stocks">
        <span class="matched-label">🎯 关联自选标的:</span>
        ${n.matched_stocks.map(s => `
          <span class="matched-stock-pill" onclick="jumpToStockFromIndustry('${s.code}')" title="点击穿透定位到 ${s.name} 行情与公告">
            ${s.name} <span class="stock-pill-code">${s.code}</span>
          </span>
        `).join('')}
      </div>
    ` : '';

    return `
      <div class="industry-card ${isHot ? 'is-hot' : ''} ${n.is_pinned ? 'is-top-pinned' : ''}" style="${n.is_pinned ? 'border-left: 4px solid #f59e0b; background: linear-gradient(180deg, #fffbeb 0%, #ffffff 28%);' : ''}">
        <div class="card-top-meta">
          <div class="meta-tags-left">
            ${pinnedHtml}
            <span class="cat-pill">${n.category || '综合'}</span>
            <span class="auth-tag" style="${authTagStyle}">${sourceIcon} ${n.source_name || '权威信源'}</span>
            <span class="score-badge ${scoreClass}">★ AI评分 ${scoreVal}</span>
          </div>
          <span class="card-time">${n.time || ''}</span>
        </div>

        <div class="card-title-text">${escapeHtml(n.title)}</div>
        <div class="card-content-text">${escapeHtml(n.content || '')}</div>

        ${n.impact_logic ? `
          <div class="card-impact-box">
            <span class="impact-label">💡 产业催化与逻辑:</span>
            <span>${escapeHtml(n.impact_logic)}</span>
          </div>
        ` : ''}

        ${matchedStocksHtml}
      </div>
    `;
  }).join('');
}

// 渲染今日早晚报卡片
function renderDailyBriefs() {
  const container = document.getElementById('daily-brief-list');
  const dateEl = document.getElementById('daily-brief-date');
  const daily = state.industry.daily;
  if (!container || !daily) return;

  if (dateEl) dateEl.textContent = daily.date || '';

  const briefs = daily.briefs || [];
  if (!briefs.length) {
    container.innerHTML = `
      <div class="empty-state" style="padding: 20px 0;">
        <span class="empty-icon">📋</span>
        <p>今日日报正在生成中...</p>
      </div>
    `;
    return;
  }

  container.innerHTML = briefs.map(b => `
    <div class="daily-brief-item" style="${b.is_core_pinned ? 'background:#fffdfa; padding:6px 8px; border-radius:6px; border:1px solid #fef3c7; margin-bottom:6px;' : ''}">
      <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:4px;">
        <div style="display:flex; align-items:center; gap:4px;">
          ${b.is_core_pinned ? '<span style="font-size:9.5px; font-weight:800; background:#fef3c7; color:#b45309; padding:1px 4px; border-radius:3px; border:1px solid #fde68a;">📌 核心</span>' : ''}
          <span class="cat-pill" style="font-size:10px; padding:1px 5px;">${b.category}</span>
        </div>
        <span class="score-badge score-high" style="font-size:10px; padding:1px 6px;">评级 ${b.score}</span>
      </div>
      <div class="daily-headline">${b.headline}</div>
      <div class="daily-summary">${b.summary}</div>
      <div style="font-size:10.5px; color:#1e40af; background:#eff6ff; padding:3px 6px; border-radius:3px;">
        <strong>受影响核心链条:</strong> ${b.key_stocks}
      </div>
    </div>
  `).join('');
}

// 渲染已接入权威与快速信源清单
function renderSourcesRadar() {
  const container = document.getElementById('sources-radar-list');
  const countBadge = document.getElementById('sources-count-badge');
  const sources = state.industry.sources || [];
  if (!container) return;

  if (countBadge) countBadge.textContent = `${sources.length} 个`;

  container.innerHTML = sources.map(s => {
    const isWechat = s.source_type === 'wechat_official';
    const typeLabel = isWechat ? '🟢 官方公号' :
                     (s.source_type === 'gov_official' ? '🏛️ 部委官方' : 
                     (s.source_type === 'association' ? '📑 行业协会' : 
                     (s.source_type === 'market_quote' ? '📊 大宗报价' : '⚡ 产业智库')));
    const badgeStyle = isWechat ? 'background:#ecfdf5; color:#065f46; border-color:#a7f3d0; font-weight:700;' : '';

    return `
      <div class="source-item-row" title="${s.description}">
        <div class="source-name-left">
          <span>${s.name}</span>
          <span style="font-size:9.5px; color:var(--text-dim);">(${s.sub_category})</span>
        </div>
        <span class="source-type-badge" style="${badgeStyle}">${typeLabel}</span>
      </div>
    `;
  }).join('');
}

// 穿透联动：从行业信息直穿资产实时监控定位标的
window.jumpToStockFromIndustry = function(code) {
  // 1. 切换 Tab 回到资产实时监控
  const btnMarket = document.getElementById('tab-btn-market');
  if (btnMarket) btnMarket.click();

  // 2. 将全局搜索设置为该股票代码或名称，或者定位泳道行
  setTimeout(() => {
    // 寻找卡片或泳道
    const cardEl = document.querySelector(`.stock-card[data-code="${code}"]`);
    if (cardEl) {
      cardEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
      cardEl.classList.add('highlight-pulse');
      setTimeout(() => cardEl.classList.remove('highlight-pulse'), 3000);
      showToast(`已穿透定位至标的 [${code}]`, 'success');
      return;
    }

    // 若未直接可见，通过搜索框精准聚焦
    if (el.searchInput) {
      el.searchInput.value = code;
      state.searchQuery = code.toLowerCase();
      if (el.searchClear) el.searchClear.style.display = 'flex';
      renderMatrix();
      showToast(`已为您筛选标的 [${code}] 行情`, 'info');
    }
  }, 100);
};

// Start Application
document.addEventListener('DOMContentLoaded', () => {
  initApp();
  initIndustryModule();
});



// ========================================================
// 融合升级模块：热力图 / 涨跌分布直方图 / 竞价试盘 / 公告角标 / 五档盘口 / 今日分时 / Ctrl+K / 提示音 / 复盘简报
// ========================================================

// 1. 巨潮公告排雷/催化微角标
function getAnnSignalBadgeHtml(code) {
  if (!state.announcements || !state.announcements.length) return '';
  const hit = state.announcements.find(a => a.code === code && a.signal_tag);
  if (!hit) return '';
  if (hit.signal_tag === 'risk') {
    return `<span class="ann-sig-badge is-risk" title="风险提示公告: ${escapeHtml(hit.title)}">⚠️雷</span>`;
  }
  if (hit.signal_tag === 'catalyst') {
    return `<span class="ann-sig-badge is-catalyst" title="利好催化公告: ${escapeHtml(hit.title)}">✨催</span>`;
  }
  return '';
}

// 2. 板块矩形树图 (Treemap 热力图)
let heatmapChartInstance = null;
function renderHeatmap(items) {
  const container = el.cardsContainer;
  if (!container || !window.echarts) return;
  if (!items.length) {
    container.innerHTML = `<div class="empty-state" style="padding:60px 20px;"><span class="empty-icon">🗺️</span><p>暂无标的可生成热力图</p></div>`;
    return;
  }
  let chartDiv = document.getElementById('heatmap-echarts-box');
  if (!chartDiv) {
    container.innerHTML = `<div id="heatmap-echarts-box" class="heatmap-container"></div>`;
    chartDiv = document.getElementById('heatmap-echarts-box');
    heatmapChartInstance = echarts.init(chartDiv);
    heatmapChartInstance.on('click', (params) => {
      if (params.data && params.data.code) {
        openDrawer(params.data.code);
      }
    });
  } else if (!heatmapChartInstance) {
    heatmapChartInstance = echarts.init(chartDiv);
  }

  const groupMap = new Map();
  items.forEach(s => {
    const g = s.group || '自选';
    if (!groupMap.has(g)) groupMap.set(g, []);
    groupMap.get(g).push(s);
  });

  const treeData = Array.from(groupMap.entries()).map(([gName, list]) => ({
    name: gName,
    children: list.map(s => {
      const pct = typeof s.pct_change === 'number' ? s.pct_change : 0;
      const amt = (typeof s.amount === 'number' && s.amount > 0) ? Math.max(100, s.amount) : 500;
      let bg = '#64748b';
      if (pct >= 5) bg = '#b91c1c';
      else if (pct >= 2) bg = '#dc2626';
      else if (pct > 0) bg = '#ef4444';
      else if (pct <= -5) bg = '#047857';
      else if (pct <= -2) bg = '#16a34a';
      else if (pct < 0) bg = '#22c55e';
      return {
        name: `${s.name}\n${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`,
        value: amt,
        code: s.code,
        pct,
        price: s.price,
        itemStyle: { color: bg, borderColor: '#ffffff', borderWidth: 1.5 },
      };
    }),
  }));

  heatmapChartInstance.setOption({
    tooltip: {
      formatter: (info) => {
        const d = info.data || {};
        if (!d.code) return `<strong>${escapeHtml(info.name)}</strong>`;
        return `<strong>${escapeHtml(d.name.split('\n')[0])} (${escapeHtml(d.code)})</strong><br/>现价: ${d.price ?? '--'} · 涨跌: ${d.pct > 0 ? '+' : ''}${Number(d.pct || 0).toFixed(2)}%<br/>成交额: ${Math.round(d.value || 0)} 万元`;
      },
    },
    series: [{
      type: 'treemap',
      roam: false,
      nodeClick: false,
      breadcrumb: { show: false },
      label: { show: true, fontSize: 11, color: '#ffffff', fontWeight: 600 },
      upperLabel: { show: true, height: 22, color: '#0f172a', backgroundColor: '#f1f5f9', fontSize: 11, fontWeight: 700 },
      levels: [{ itemStyle: { borderColor: '#e2e8f0', borderWidth: 2, gapWidth: 2 } }],
      data: treeData,
    }],
  }, true);
  heatmapChartInstance.resize();
}

// 3. 早盘集合竞价试盘条 (9:15-9:25)
function renderCallAuctionBar(ms) {
  const bar = document.getElementById('call-auction-bar');
  const listEl = document.getElementById('call-auction-list');
  if (!bar || !listEl) return;
  const isAuction = (ms && ms.cn && ms.cn.session === 'call_auction') || (ms && ms.hk && ms.hk.session === 'pos_auction');
  if (!isAuction || !state.quotes.length) {
    bar.style.display = 'none';
    return;
  }
  const movers = [...state.quotes]
    .filter(q => typeof q.pct_change === 'number' && Math.abs(q.pct_change) >= 0.5)
    .sort((a, b) => Math.abs(b.pct_change) - Math.abs(a.pct_change))
    .slice(0, 6);
  if (!movers.length) {
    bar.style.display = 'none';
    return;
  }
  bar.style.display = 'flex';
  listEl.innerHTML = movers.map(m => {
    const cls = m.pct_change > 0 ? 'is-up' : 'is-down';
    return `<div class="ah-idx-chip ${cls}" onclick="openDrawer('${escapeJsArg(m.code)}')"><span class="ah-idx-name">${escapeHtml(m.name)}</span><span class="ah-idx-pct">${m.pct_change > 0 ? '+' : ''}${m.pct_change.toFixed(2)}%</span></div>`;
  }).join('');
}

// 4. 详情抽屉：五档盘口与当日分时图
function renderOrderbook(stock) {
  const obEl = document.getElementById('drawer-orderbook');
  if (!obEl) return;
  const ob = stock && stock.orderbook;
  if (!ob || ((!ob.bids || !ob.bids.length) && (!ob.asks || !ob.asks.length))) {
    obEl.style.display = 'none';
    return;
  }
  obEl.style.display = 'grid';
  const asksHtml = (ob.asks || []).slice().reverse().map((row, idx) => {
    const lvl = (ob.asks.length - idx);
    return `<div class="ob-row ob-ask"><span>卖${lvl}</span><span>${Number(row[0]).toFixed(2)}</span><span>${row[1]}手</span></div>`;
  }).join('');
  const bidsHtml = (ob.bids || []).map((row, idx) => {
    return `<div class="ob-row ob-bid"><span>买${idx + 1}</span><span>${Number(row[0]).toFixed(2)}</span><span>${row[1]}手</span></div>`;
  }).join('');
  obEl.innerHTML = `
    <div><div class="ob-col-title">盘口卖盘 (五档)</div>${asksHtml || '<div style="color:var(--text-muted);">暂无</div>'}</div>
    <div><div class="ob-col-title">盘口买盘 (五档)</div>${bidsHtml || '<div style="color:var(--text-muted);">暂无</div>'}</div>
  `;
}

async function loadAndRenderMinuteChart(code) {
  if (!window.echarts || !el.chartEl) return;
  if (!state.chartInstance) state.chartInstance = echarts.init(el.chartEl);
  try {
    const resp = await fetch(`/api/stock/${encodeURIComponent(code)}/minute`);
    const data = await resp.json();
    const pts = (data && data.points) || [];
    if (!pts.length) {
      state.chartInstance.setOption({
        graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: '暂无当日分时数据', fill: '#64748b', font: '600 13px sans-serif' } }],
        xAxis: { show: false }, yAxis: { show: false }, series: [],
      }, true);
      return;
    }
    const times = pts.map(p => p.time);
    const prices = pts.map(p => p.price);
    const avgs = pts.map(p => p.avg_price);
    const vols = pts.map(p => p.volume);
    const prevClose = data.prev_close;

    state.chartInstance.setOption({
      animation: false,
      graphic: null,
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [
        { left: 52, right: 24, top: 24, height: '58%' },
        { left: 52, right: 24, top: '72%', height: '18%' },
      ],
      xAxis: [
        { type: 'category', data: times, boundaryGap: false, axisLabel: { color: '#64748b', fontSize: 10 } },
        { type: 'category', gridIndex: 1, data: times, boundaryGap: false, axisLabel: { show: false } },
      ],
      yAxis: [
        { type: 'value', scale: true, splitLine: { lineStyle: { color: '#f1f5f9' } }, axisLabel: { color: '#334155', fontSize: 10 } },
        { type: 'value', gridIndex: 1, splitLine: { show: false }, axisLabel: { show: false } },
      ],
      series: [
        {
          name: '分时价格', type: 'line', data: prices, showSymbol: false,
          lineStyle: { color: '#2563eb', width: 2 },
          areaStyle: { color: 'rgba(37, 99, 235, 0.10)' },
          markLine: prevClose ? { silent: true, symbol: 'none', lineStyle: { color: '#94a3b8', type: 'dashed' }, data: [{ yAxis: prevClose }] } : undefined,
        },
        { name: '均价线', type: 'line', data: avgs, showSymbol: false, lineStyle: { color: '#d97706', width: 1.5 } },
        { name: '分时成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vols, itemStyle: { color: '#94a3b8' } },
      ],
    }, true);
    state.chartInstance.resize();
  } catch (e) {
    console.warn('分时图加载失败:', e);
  }
}

// 5. 全市场涨跌幅分布直方图弹窗
function openBreadthModal() {
  const modal = document.getElementById('modal-breadth-dist');
  const chartBox = document.getElementById('breadth-dist-chart');
  const sumBox = document.getElementById('breadth-dist-summary');
  if (!modal || !chartBox || !window.echarts) return;
  const mb = state.lastBreadthData || {};
  modal.style.display = 'flex';
  if (sumBox) {
    sumBox.textContent = mb.status === 'success'
      ? `全市场 ${mb.total_count} 只：上涨 ${mb.up_count} 家 · 平盘 ${mb.flat_count} 家 · 下跌 ${mb.down_count} 家 · 两市成交额 ${mb.total_amount_yi} 亿元`
      : '全市场分布数据暂未就绪';
  }
  const dist = mb.distribution || [];
  const chart = echarts.init(chartBox);
  if (!dist.length) {
    chart.setOption({ graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: '暂无区间分布明细', fill: '#64748b' } }] }, true);
    return;
  }
  chart.setOption({
    tooltip: { trigger: 'axis' },
    grid: { left: 45, right: 20, top: 20, bottom: 40 },
    xAxis: { type: 'category', data: dist.map(d => d.label), axisLabel: { fontSize: 10, rotate: 35 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#f1f5f9' } } },
    series: [{
      type: 'bar',
      data: dist.map(d => ({
        value: d.count,
        itemStyle: { color: d.bucket > 0 ? '#dc2626' : (d.bucket < 0 ? '#16a34a' : '#94a3b8') },
      })),
    }],
  }, true);
  chart.resize();
}

// 6. Ctrl+K 万能命令面板 & 分级提示音 & 盘后客观复盘简报
function playAlertNotification(alert) {
  if (!state.soundEnabled) return;
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      const isUp = (alert.pct_change || 0) >= 0;
      osc.frequency.setValueAtTime(isUp ? 880 : 440, ctx.currentTime);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.25);
    }
    if ('Notification' in window && Notification.permission === 'granted') {
      new Notification(`【异动预警】${alert.name} (${alert.code})`, { body: alert.message });
    }
  } catch (_) {}
}

function openCmdPalette() {
  const modal = document.getElementById('modal-cmd-palette');
  const input = document.getElementById('cmd-palette-input');
  if (!modal || !input) return;
  modal.style.display = 'flex';
  input.value = '';
  renderCmdList('');
  setTimeout(() => input.focus(), 30);
}

function renderCmdList(query) {
  const listEl = document.getElementById('cmd-palette-list');
  if (!listEl) return;
  const kw = query.trim().toLowerCase();
  const actions = [
    { label: '🗺️ 切换视图：板块热力图 (Treemap)', hint: '动作', run: () => document.querySelector('#view-mode [data-view="heatmap"]')?.click() },
    { label: '⚡ 切换视图：极简高密度盯盘', hint: '动作', run: () => document.querySelector('#view-mode [data-view="mini"]')?.click() },
    { label: '⊞ 切换视图：分组泳道排布', hint: '动作', run: () => document.querySelector('#view-mode [data-view="grouped"]')?.click() },
    { label: '📝 生成当日客观复盘简报', hint: '工具', run: () => openDailyRecapModal() },
    { label: '📊 查看全市场涨跌幅分布直方图', hint: '数据', run: () => openBreadthModal() },
    { label: '🔄 立即刷新行情与情报', hint: '动作', run: () => el.btnRefresh?.click() },
  ];
  const matchedActions = actions.filter(a => !kw || a.label.toLowerCase().includes(kw));
  const matchedStocks = (state.quotes || [])
    .filter(q => !kw || q.code.toLowerCase().includes(kw) || q.name.toLowerCase().includes(kw))
    .slice(0, 8)
    .map(q => ({
      label: `📈 ${q.name} (${q.code}) · ${formatPrice(q)} (${typeof q.pct_change === 'number' ? (q.pct_change > 0 ? '+' : '') + q.pct_change.toFixed(2) + '%' : '--'})`,
      hint: q.group || '标的',
      run: () => openDrawer(q.code),
    }));
  const combined = [...matchedActions, ...matchedStocks];
  listEl.innerHTML = combined.map((item, idx) => `
    <div class="cmd-item" data-cmd-idx="${idx}">
      <span>${escapeHtml(item.label)}</span>
      <span style="color:var(--text-muted); font-size:11px;">${escapeHtml(item.hint)}</span>
    </div>
  `).join('');
  listEl.querySelectorAll('.cmd-item').forEach((node, idx) => {
    node.addEventListener('click', () => {
      document.getElementById('modal-cmd-palette').style.display = 'none';
      combined[idx].run();
    });
  });
}

function openDailyRecapModal() {
  const modal = document.getElementById('modal-daily-recap');
  const ta = document.getElementById('recap-textarea');
  if (!modal || !ta) return;
  const nowStr = new Date().toLocaleString('zh-CN', { hour12: false });
  const coreCodes = ['000001.SH', '399001.SZ', '399006.SZ', '000688.SH', 'HSI.HK', 'HSTECH.HK'];
  const byCode = new Map((state.quotes || []).map(q => [q.code, q]));
  const idxLines = coreCodes.map(c => {
    const q = byCode.get(c);
    if (!q) return `- ${c}: --`;
    const pct = typeof q.pct_change === 'number' ? `${q.pct_change >= 0 ? '+' : ''}${q.pct_change.toFixed(2)}%` : '--';
    return `- ${q.name} (${c}): ${formatPrice(q)} (${pct})`;
  }).join('\n');

  const s = state.lastSentimentData || {};
  const mb = state.lastBreadthData || {};
  const breadthLine = mb.status === 'success'
    ? `上涨 ${mb.up_count} 家 / 下跌 ${mb.down_count} 家 / 平盘 ${mb.flat_count} 家，两市成交额 ${mb.total_amount_yi} 亿元`
    : '全市场分布暂缺';

  const validStocks = (state.quotes || []).filter(q => q.asset_type !== 'index' && typeof q.pct_change === 'number');
  const topUp = [...validStocks].sort((a, b) => b.pct_change - a.pct_change).slice(0, 5)
    .map(q => `- ${q.name} (${q.code}): +${q.pct_change.toFixed(2)}%`).join('\n');
  const topDown = [...validStocks].sort((a, b) => a.pct_change - b.pct_change).slice(0, 5)
    .map(q => `- ${q.name} (${q.code}): ${q.pct_change.toFixed(2)}%`).join('\n');

  const alertLines = (state.alerts || []).slice(0, 5)
    .map(a => `- [${a.time_short || a.time}] ${a.name} (${a.code}): ${a.message}${a.attribution?.summary ? ' | ' + a.attribution.summary : ''}`).join('\n') || '- 今日暂无触发预警';

  ta.value = [
    `# QUANT RADAR 盘面客观复盘简报`,
    `生成时间: ${nowStr}`,
    ``,
    `## 1. A/H 核心基准表现`,
    idxLines,
    ``,
    `## 2. 两市生态与短线情绪`,
    `- 两市广度: ${breadthLine}`,
    `- 情绪温度: ${s.sentiment_score ?? '--'}/100 (${s.sentiment_phase || '--'}) | 涨停 ${s.zt_count ?? '--'} / 跌停 ${s.dt_count ?? '--'} / 炸板率 ${s.broken_board_rate ?? '--'}% / 最高连板 ${s.max_height ?? '--'}板`,
    ``,
    `## 3. 自选池领涨 Top 5`,
    topUp || '- 无',
    ``,
    `## 4. 自选池领跌 Top 5`,
    topDown || '- 无',
    ``,
    `## 5. 今日异动预警与归因 (最近 5 条)`,
    alertLines,
  ].join('\n');

  modal.style.display = 'flex';
}

(function bindEnhancedControls() {
  document.getElementById('breadth-box')?.addEventListener('click', openBreadthModal);
  document.getElementById('btn-close-breadth')?.addEventListener('click', () => {
    document.getElementById('modal-breadth-dist').style.display = 'none';
  });
  document.getElementById('btn-cmd-palette')?.addEventListener('click', openCmdPalette);
  document.getElementById('cmd-palette-input')?.addEventListener('input', (e) => renderCmdList(e.target.value));
  document.getElementById('modal-cmd-palette')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-cmd-palette') e.target.style.display = 'none';
  });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openCmdPalette();
    } else if (e.key === 'Escape') {
      const cp = document.getElementById('modal-cmd-palette');
      if (cp) cp.style.display = 'none';
    }
  });

  const soundBtn = document.getElementById('btn-sound-toggle');
  const soundIcon = document.getElementById('sound-icon');
  if (soundIcon) soundIcon.textContent = state.soundEnabled ? '🔔' : '🔇';
  soundBtn?.addEventListener('click', () => {
    state.soundEnabled = !state.soundEnabled;
    localStorage.setItem('jiankong_sound', state.soundEnabled ? '1' : '0');
    if (soundIcon) soundIcon.textContent = state.soundEnabled ? '🔔' : '🔇';
    if (state.soundEnabled && 'Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission().catch(() => {});
    }
    showToast(state.soundEnabled ? '已开启异动提示音' : '已静音异动提示音', 'info');
  });

  document.getElementById('btn-daily-recap')?.addEventListener('click', openDailyRecapModal);
  document.getElementById('btn-close-recap')?.addEventListener('click', () => {
    document.getElementById('modal-daily-recap').style.display = 'none';
  });
  document.getElementById('btn-close-recap-2')?.addEventListener('click', () => {
    document.getElementById('modal-daily-recap').style.display = 'none';
  });
  document.getElementById('btn-copy-recap')?.addEventListener('click', async () => {
    const ta = document.getElementById('recap-textarea');
    if (!ta) return;
    try {
      await navigator.clipboard.writeText(ta.value);
      showToast('复盘简报 Markdown 已复制到剪贴板', 'success');
    } catch (_) {
      ta.select();
      document.execCommand('copy');
      showToast('复盘简报已复制', 'success');
    }
  });
})();
