/* ═══════════════════════════════════════════════════
   量化趋势预测系统 v2.0 — Dashboard Logic
   PyObjC WKWebView 原生窗口 · Flask 同源服务
   单X轴K线+成交量+MACD对齐 · 分时图 · 操作指导
   ═══════════════════════════════════════════════════ */

// ── State ──
console.log('[QuantTrend] dashboard.js v3.0.6');
const state = {
  stocks: {},
  activeCode: null,
  klineRange: 120,
  charts: {},
  connected: false,
  positions: {},
  currentStrategy: 'adaptive', // 默认自适应
};

// 策略选择器
function getCurrentStrategy() {
  const sel = document.getElementById('strategy-selector');
  return sel ? sel.value : state.currentStrategy;
}
function onStrategyChange() {
  state.currentStrategy = getCurrentStrategy();
  loadData();  // 重新加载看板数据
  if (state.activeCode) loadBacktest(state.activeCode);
}
  // Intraday / replay
  activeChart: 'daily',  // 'daily' or 'intraday'
  intradayData: null,     // {code, date, minutes: [...], open, high, low, last_price}
  replayIndex: 0,
  replayTimer: null,
  replaySpeed: 1,         // 1x, 2x, 4x
  replaySpeeds: [1, 2, 4, 8],
  isReplaying: false,
};

// ── API Client (same-origin, page served by Flask)
async function api(path, options = {}) {
  const defaultOptions = { signal: AbortSignal.timeout(20000) };
  const finalOptions = { ...defaultOptions, ...options };
  const resp = await fetch(path, finalOptions);
  if (!resp.ok) {
    let errMsg = `HTTP ${resp.status}`;
    try { const d = await resp.json(); errMsg = d.error || errMsg; } catch (e) { /* ignore */ }
    throw new Error(errMsg);
  }
  return resp.json();
}

// ── Init ──
async function init() {
  // 迁移：把 localStorage 里的旧持仓数据迁到后端 positions.json
  await migrateLocalStoragePositions();

  // 加载持仓数据（从后端）
  try {
    const posData = await api('/api/positions');
    state.positions = (posData && posData.positions) || {};
    console.log('[Positions] loaded', Object.keys(state.positions).length, 'positions');
  } catch (e) {
    console.warn('[Positions] load failed, using empty', e.message);
    state.positions = {};
  }

  loadData();

  // Chart range buttons
  document.querySelectorAll('.range-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.range-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.klineRange = parseInt(btn.dataset.range);
      renderMainChart();
    });
  });

  document.getElementById('btn-refresh').addEventListener('click', refreshAllData);
  // 策略选择器
  const strategySel = document.getElementById('strategy-selector');
  if (strategySel) {
    strategySel.addEventListener('change', onStrategyChange);
    state.currentStrategy = strategySel.value;
  }
  window.addEventListener('resize', () => Object.values(state.charts).forEach(c => c && c.resize()));
  bindIntradayEvents();
  bindStockPoolEvents();

  // 静默刷新数据（后台执行，不阻塞 UI）
  setTimeout(() => refreshSilently(), 1500);
}

// ── Data Loading ──
async function loadData() {
  setConnectionStatus('connecting');
  try {
    const data = await api(`/api/dashboard?strategy=${getCurrentStrategy()}`);
    // 无论是否有股票数据，都先隐藏 loading 遮罩，让用户能看到 UI
    document.getElementById('loading-overlay').classList.add('hidden');

    if (!data || !data.stocks || data.stocks.length === 0) {
      showError('无股票数据，请在左侧搜索添加股票或点击刷新按钮');
      renderStockList();
      return;
    }
    data.stocks.forEach(s => { state.stocks[s.code] = s; });
    renderStockList();
    setConnectionStatus('connected');

    const codes = Object.keys(state.stocks);
    if (codes.length > 0) selectStock(codes[0]);

    document.getElementById('loading-overlay').classList.add('hidden');
    document.getElementById('last-update').textContent = `数据更新: ${new Date().toLocaleTimeString('zh-CN')}`;
  } catch (e) {
    console.error('[Load] Failed:', e);
    setConnectionStatus('error');
    showError(`数据加载失败: ${e.message}`);
  }
}

async function refreshAllData() {
  setConnectionStatus('connecting');
  document.getElementById('loading-overlay').classList.remove('hidden');
  try {
    await api('/api/refresh');
    await loadData();
    if (state.activeCode) selectStock(state.activeCode);
  } catch (e) {
    showError('刷新失败: ' + e.message);
  }
}

async function refreshSilently() {
  """
  静默刷新数据（不显示 loading，不阻塞 UI）
  在 init() 中调用，让 App 启动时自动在后台更新数据
  """
  try {
    setConnectionStatus('connecting');
    const resp = await api('/api/refresh?silent=1');
    console.log('[Refresh] silent refresh complete', resp);
    // 静默重新加载数据
    await loadData();
    if (state.activeCode) selectStock(state.activeCode);
    setConnectionStatus('connected');
    console.log('[Refresh] data reloaded after silent refresh');
  } catch (e) {
    console.warn('[Refresh] silent refresh failed', e.message);
    // 静默失败，不影响用户操作
  }
}

// ── Stock List ──
function renderStockList() {
  const list = document.getElementById('stock-list');
  list.innerHTML = '';
  Object.entries(state.stocks).forEach(([code, stock]) => {
    const div = document.createElement('div');
    div.className = 'stock-item' + (code === state.activeCode ? ' active' : '');
    div.dataset.code = code;

    const sig = stock.signal || {};
    const score = sig.score || 0;
    let scoreClass = score >= 58 ? 'score-buy' : (score <= 42 ? 'score-sell' : 'score-hold');
    let signalText = score >= 58 ? '买入' : (score <= 42 ? '卖出' : '观望');

    const kline = stock.kline || [];
    const price = kline.length > 0 ? (kline[kline.length - 1].close ?? '--') : '--';

    div.innerHTML = `
      <div class="stock-item-info">
        <span class="stock-item-code">${code}</span>
        <span class="stock-item-name">${stock.name}</span>
      </div>
      <div class="stock-item-meta">
        <span class="stock-item-price">${typeof price === 'number' ? price.toFixed(2) : price}</span>
        <span class="stock-item-score ${scoreClass}">${score.toFixed(0)} ${signalText}</span>
        <button class="btn-delete-stock" data-code="${code}" title="删除 ${stock.name}(${code})">×</button>
      </div>`;
    div.addEventListener('click', (e) => {
      // If clicking delete button, don't select
      if (e.target.classList.contains('btn-delete-stock')) return;
      selectStock(code);
    });
    list.appendChild(div);
  });
}

async function selectStock(code) {
  state.activeCode = code;
  document.querySelectorAll('.stock-item').forEach(el =>
    el.classList.toggle('active', el.dataset.code === code));

  try { renderMetrics(code); } catch(e) { console.error('[renderMetrics]', e); }
  try { renderMainChart(); } catch(e) { console.error('[renderMainChart]', e); }
  if (state.activeChart === 'intraday') {
    fetchIntradayData(code).then(data => {
      if (data && data.minutes) { state.intradayData = data; renderIntradayChart(data.minutes); }
    }).catch(function(e) { console.error('[intraday init]', e); });
  }
  try { renderStrategyPanel(code); } catch(e) { console.error('[renderStrategyPanel]', e); }
  loadBacktest(code);
  loadGuidance(code);
}

// ══════════════════════════════
//  Metrics Bar
// ══════════════════════════════
function renderMetrics(code) {
  const stock = state.stocks[code]; if (!stock) return;
  const kline = stock.kline; if (!kline || !kline.length) return;

  const last = kline[kline.length - 1], prev = kline.length > 1 ? kline[kline.length - 2] : last;
  const chg = prev.close ? ((last.close - prev.close) / prev.close * 100) : 0;
  const sig = stock.signal || {}, sc = sig.score || 0;

  const fmtPrice = (v, prefix='¥') => typeof v === 'number' ? `${prefix}${v.toFixed(2)}` : v;
  const fmtPct = (v, decimals=2) => (v >= 0 ? '+' : '') + v.toFixed(decimals) + '%';
  const cls = v => v >= 0 ? 'up' : 'down';

  document.getElementById('metric-price').innerHTML =
    `<span class="metric-label">最新价</span><span class="metric-value">${fmtPrice(last.close)}</span><span class="metric-change ${cls(chg)}">${fmtPct(chg)}</span>`;
  document.getElementById('metric-score').innerHTML =
    `<span class="metric-label">趋势评分</span><span class="metric-value">${sc.toFixed(0)}</span><span class="metric-sub">/100</span>`;

  const sigText = sig.signal || '--', sigCls = sc >= 58 ? 'signal-buy' : (sc <= 42 ? 'signal-sell' : 'signal-hold');
  document.getElementById('metric-signal').innerHTML =
    `<span class="metric-label">策略信号</span><span class="metric-value signal-text ${sigCls}">${sigText}</span>`;

  document.getElementById('metric-volume').innerHTML =
    `<span class="metric-label">成交量</span><span class="metric-value">${(last.volume||0)>10000?((last.volume)/10000).toFixed(1)+'万':(last.volume||0).toLocaleString()}</span><span class="metric-sub">手</span>`;
  document.getElementById('metric-ma').innerHTML =
    `<span class="metric-label">MA20</span><span class="metric-value">${typeof last.ma20 === 'number'?fmtPrice(last.ma20,''):last.ma20||'--'}</span>`;

  document.getElementById('chart-title').textContent = `${stock.name} (${code})`;
}

// ═══════════════════════════════════════
//  MAIN CHART — K线 + 成交量 + MACD (单X轴)
// ═══════════════════════════════════════
function renderMainChart() {
  const code = state.activeCode; if (!code) return;
  const stock = state.stocks[code]; if (!stock || !stock.kline) return;

  let kl = stock.kline;
  if (kl.length > state.klineRange) kl = kl.slice(-state.klineRange);

  const dates = kl.map(d => d.date ? d.date.slice(5) : '');
  const ohlc = kl.map(d => [d.open, d.close, d.low, d.high]);
  const vol = kl.map(d => d.volume || 0);
  const volMa5 = kl.map(d => d.vol_ma5);
  const isUp = kl.map(d => (d.close || 0) >= (d.open || 0));
  const ma5 = kl.map(d => d.ma5), ma10 = kl.map(d => d.ma10), ma20 = kl.map(d => d.ma20), ma60 = kl.map(d => d.ma60);
  const dif = kl.map(d => d.macd_dif || 0), dea = kl.map(d => d.macd_dea || 0), hist = kl.map(d => (d.macd_hist || 0) * 2);

  const dom = document.getElementById('main-chart'); if (!dom) return;

  if (!state.charts.main) state.charts.main = echarts.init(dom, 'dark');
  const chart = state.charts.main;

  // Build markPoint data from backtest signals (loaded separately)
  const buyMarks = [], sellMarks = [];
  if (stock._signalMarkers) {
    stock._signalMarkers.forEach(m => {
      const idx = kl.findIndex(k => k.date && m.date && k.date.startsWith(m.date));
      if (idx >= 0 && idx < kl.length - 2) {  // skip very recent
        const pt = m.type === 'buy' ?
          { coord: [idx, kl[idx].low * 0.985], name: `买入\n${m.score}分`, value: '买' } :
          { coord: [idx, kl[idx].high * 1.015], name: `卖出\n${m.score}分`, value: '卖' };
        (m.type === 'buy' ? buyMarks : sellMarks).push(pt);
      }
    });
  }

  const option = {
    backgroundColor: '#0d1117',
    animation: false,
    axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: '#161b22', color: '#e2e8f0' } },
    legend: { data: ['MA5','MA10','MA20','MA60'], top: 4, textStyle: { color: '#8b949e', fontSize: 10 },
               itemWidth: 16, itemHeight: 2, itemGap: 12 },
    grid: [
      { left: 56, right: 12, top: 28, height: '50%' },   // K线
      { left: 56, right: 12, top: '65%', height: '14%' },  // Volume
      { left: 56, right: 12, top: '84%', height: '14%' },  // MACD
    ],
    xAxis: [
      { type: 'category', data: dates, gridIndex: 0,
        axisLine: { lineStyle: { color: '#21262d' } }, axisLabel: { show: false },
        axisTick: { show: false }, boundaryGap: true },
      { type: 'category', data: dates, gridIndex: 1,
        axisLine: { lineStyle: { color: '#21262d' } }, axisLabel: { show: false },
        axisTick: { show: false }, boundaryGap: true },
      { type: 'category', data: dates, gridIndex: 2,
        axisLine: { lineStyle: { color: '#30363d' } },
        axisLabel: { color: '#484f58', fontSize: 9, formatter: v => v.slice(5) },
        axisTick: { show: false }, boundaryGap: true },
    ],
    yAxis: [
      { scale: true, gridIndex: 0, splitLine: { lineStyle: { color: '#1a2332' } },
        axisLine: { show: true, lineStyle: { color: '#21262d' } },
        axisLabel: { color: '#484f58', fontSize: 9 } },
      { scale: true, gridIndex: 1, splitNumber: 2, splitLine: { show: false },
        axisLine: { show: true, lineStyle: { color: '#21262d' } },
        axisLabel: { color: '#484f58', fontSize: 9, formatter: v => (v/10000).toFixed(0)+'万' },
        axisTick: { show: false } },
      { scale: true, gridIndex: 2, splitNumber: 3, splitLine: { show: false },
        axisLine: { show: true, lineStyle: { color: '#21262d' } },
        axisLabel: { color: '#484f58', fontSize: 9 }, axisTick: { show: false } },
    ],
    tooltip: {
      trigger: 'axis', backgroundColor: '#161b22', borderColor: '#30363d',
      textStyle: { color: '#e2e8f0', fontSize: 11 },
      formatter: function(params) {
        const i = params[0]?.dataIndex;
        if (i == null) return '';
        const d = kl[i];
        let html = `${d.date}<br/>`;
        html += `开:${d.open?.toFixed(2)} 高:${d.high?.toFixed(2)}<br/>低:${d.low?.toFixed(2)} 收:${d.close?.toFixed(2)}<br/>量:${((d.volume||0)/10000).toFixed(1)}万手`;
        params.forEach(p => {
          if (p.seriesName && p.seriesName.includes('MA') && p.value != null)
            html += `<br/>${p.seriesName}: ${typeof p.value === 'number' ? p.value.toFixed(2) : p.value}`;
          else if (p.seriesName === 'DIF' || p.seriesName === 'DEA')
            html += `<br/>${p.seriesName}: ${(p.value||0).toFixed(2)}`;
        });
        return html;
      }
    },
    series: [
      // K线 (grid 0)
      {
        name: 'K线', type: 'candlestick', xAxisIndex: 0, yAxisIndex: 0,
        data: ohlc,
        itemStyle: { color: '#ef4444', color0: '#22c55e', borderColor: '#ef4444', borderColor0: '#22c55e' },
        markPoint: {
          symbol: 'triangle', symbolSize: 10, silent: true,
          label: { fontSize: 8, offset: [0, -6] },
          data: [
            ...buyMarks.map(m => ({ ...m, itemStyle: { color: '#ef4444' } })),
            ...sellMarks.map(m => ({ ...m, itemStyle: { color: '#22c55e' } })),
          ]
        },
      },
      { name: 'MA5', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma5,
        smooth: true, lineStyle: { width: 1, color: '#f59e0b' }, symbol: 'none', showSymbol: false },
      { name: 'MA10', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma10,
        smooth: true, lineStyle: { width: 1, color: '#8b5cf6' }, symbol: 'none', showSymbol: false },
      { name: 'MA20', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma20,
        smooth: true, lineStyle: { width: 1.5, color: '#3b82f6' }, symbol: 'none', showSymbol: false },
      { name: 'MA60', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: ma60,
        smooth: true, lineStyle: { width: 1, color: '#06b6d4' }, symbol: 'none', showSymbol: false },
      // BOLL bands (grid 0)
      ...(kl.some(d => d.boll_upper != null) ? [{
        name: 'BOLL上', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: kl.map(d => d.boll_upper),
        lineStyle: { width: 0.5, color: 'rgba(239,68,68,0.35)', type: 'dashed' }, symbol: 'none',
      }] : []),
      ...(kl.some(d => d.boll_lower != null) ? [{
        name: 'BOLL下', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: kl.map(d => d.boll_lower),
        lineStyle: { width: 0.5, color: 'rgba(34,197,94,0.35)', type: 'dashed' }, symbol: 'none',
      }] : []),

      // Volume (grid 1)
      {
        name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1,
        data: vol.map((v, i) => ({
          value: v,
          itemStyle: { color: isUp[i] ? 'rgba(239,68,68,0.7)' : 'rgba(34,197,94,0.7)' }
        })),
      },
      { name: 'VOL_MA5', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: volMa5,
        smooth: true, lineStyle: { width: 1, color: '#f59e0b', opacity: 0.6 }, symbol: 'none' },

      // MACD (grid 2)
      {
        name: 'MACD柱', type: 'bar', xAxisIndex: 2, yAxisIndex: 2,
        data: hist.map(v => ({ value: v, itemStyle: { color: v >= 0 ? 'rgba(239,68,68,0.55)' : 'rgba(34,197,94,0.55)' } })),
      },
      { name: 'DIF', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: dif,
        lineStyle: { width: 1, color: '#e2e8f0' }, symbol: 'none' },
      { name: 'DEA', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: dea,
        lineStyle: { width: 1, color: '#f59e0b' }, symbol: 'none' },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1, 2], start: Math.max(0, 100 - (state.klineRange / kl.length * 100)), end: 100 },
    ],
  };
  chart.setOption(option, true);
}

// ════════════════════════════
//  Intraday Chart (分时图)
// ════════════════════════════
async function renderIntradayChart(code) {
  const dom = document.getElementById('intraday-chart'); if (!dom) return;
  if (!state.charts.intraday) state.charts.intraday = echarts.init(dom, 'dark');
  const chart = state.charts.intraday;

  try {
    const data = await api(`/api/intraday/${code}`);
    if (!data.data || data.data.length === 0) {
      chart.setOption({
        backgroundColor: '#0d1117', title: { text: '暂无分时数据（非交易时段）', left: 'center', top: '40%',
                   textStyle: { color: '#484f58', fontSize: 13 } },
        grid: { top: 0, bottom: 0, left: 0, right: 0 },
        xAxis: { show: false }, yAxis: { show: false },
      }, true);
      return;
    }

    const pts = data.data;
    const times = pts.map(p => p.time || '');
    const prices = pts.map(p => p.price || 0);
    const avgLine = pts.map(p => p.avg || 0);
    const volumes = pts.map(p => p.volume || 0);
    const prevClose = data.prev_close || (pts.length > 0 ? prices[0] : 0);

    // Compute percentage from prev close
    const pctPrices = prices.map(p => prevClose > 0 ? ((p - prevClose) / prevClose * 100) : 0);

    chart.setOption({
      backgroundColor: '#0d1117',
      animation: false,
      tooltip: {
        trigger: 'axis', backgroundColor: '#161b22', borderColor: '#30363d',
        textStyle: { color: '#e2e8f0', fontSize: 11 },
        formatter: function(params) {
          const i = params[0]?.dataIndex;
          if (i == null) return '';
          const t = times[i];
          const p = prices[i];
          const pct = prevClose > 0 ? ((p - prevClose) / prevClose * 100).toFixed(2) : '--';
          return `${t}<br/>现价: ¥${p.toFixed(2)}<br/>涨幅: ${pct}%<br/>均价: ¥${avgLine[i].toFixed(2)}`;
        }
      },
      legend: { data: ['分时价','均价','成交量'], top: 2, textStyle: { color: '#8b949e', fontSize: 10 },
                 itemWidth: 16, itemHeight: 2, itemGap: 12 },
      grid: [
        { left: 60, right: 12, top: 24, height: '60%' },
        { left: 60, right: 12, top: '70%', height: '25%' },
      ],
      xAxis: [
        { type: 'category', data: times, gridIndex: 0, axisLine: { lineStyle: { color: '#21262d' } },
          axisLabel: { color: '#484f58', fontSize: 8, rotate: 45, interval: Math.floor(times.length / 8) }, boundaryGap: false },
        { type: 'category', data: times, gridIndex: 1, axisLine: { lineStyle: { color: '#21262d' } },
          axisLabel: { show: false }, boundaryGap: false },
      ],
      yAxis: [
        { scale: true, gridIndex: 0, splitLine: { lineStyle: { color: '#1a2332' } },
          axisLine: { show: true, lineStyle: { color: '#21262d' } },
          axisLabel: { color: '#484f58', fontSize: 9, formatter: v => (prevClose > 0 ? ((v-prevClose)/prevClose*100).toFixed(1)+'%' : v.toFixed(2)) } },
        { scale: true, gridIndex: 1, splitLine: { show: false },
          axisLine: { show: true, lineStyle: { color: '#21262d' } },
          axisLabel: { color: '#484f58', fontSize: 9 }, axisTick: { show: false } },
      ],
      series: [
        { name: '分时价', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
          data: prices, smooth: true, lineStyle: { width: 1.5, color: '#3b82f6' },
          areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
            colorStops: [{ offset: 0, color: 'rgba(59,130,246,0.15)' }, { offset: 1, color: 'rgba(59,130,246,0)' }]
          }}, showSymbol: false, symbol: 'none' },
        { name: '均价', type: 'line', xAxisIndex: 0, yAxisIndex: 0,
          data: avgLine, lineStyle: { width: 1, color: '#f59e0b', type: 'dashed' }, showSymbol: false },
        { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1,
          data: volumes.map((v, i) => ({
            value: v, itemStyle: { color: i > 0 && prices[i] >= prices[i-1] ? 'rgba(239,68,68,0.5)' : 'rgba(34,197,94,0.5)' }
          })) },
      ],
    }, true);
  } catch (e) {
    console.error('[Intraday]', e);
  }
}

// ═════════════════════════════
//  Strategy Panel
// ═════════════════════════════
function renderStrategyPanel(code) {
  const stock = state.stocks[code]; if (!stock) return;
  const sig = stock.signal || {}, sc = sig.score || 0;

  // Score ring
  const arc = document.getElementById('score-arc');
  const circ = 2 * Math.PI * 52;
  arc.setAttribute('stroke-dasharray', `${(sc / 100) * circ} ${circ}`);
  const rc = sc >= 58 ? '#ef4444' : (sc <= 42 ? '#22c55e' : '#3b82f6');
  arc.setAttribute('stroke', rc);
  document.getElementById('score-number').textContent = sc.toFixed(0);
  document.getElementById('score-number').setAttribute('fill', rc);

  // Signal box
  const sb = document.getElementById('strategy-signal-box');
  sb.className = 'signal-box ' + (sc >= 58 ? 'buy' : (sc <= 42 ? 'sell' : 'neutral'));
  sb.querySelector('.signal-label').textContent = sig.signal || '--';
  sb.querySelector('.signal-desc').textContent = `${sig.direction || '--'} · ${sig.strength || '--'}`;

  // Dimension bars
  const dims = [
    { n: '均线', k: 'ma_score', m: 20 }, { n: 'MACD', k: 'macd_score', m: 15 },
    { n: 'KDJ', k: 'kdj_score', m: 10 }, { n: 'BOLL', k: 'boll_score', m: 10 },
    { n: 'RSI', k: 'rsi_score', m: 10 }, { n: 'DMI', k: 'dmi_score', m: 10 },
    { n: '量能', k: 'volume_score', m: 10 }, { n: '动量', k: 'momentum_score', m: 15 },
  ];
  document.getElementById('strategy-dims').innerHTML = dims.map(d => {
    const v = sig[d.k] || 0, pct = Math.min(100, (v / d.m) * 100),
      c = pct >= 70 ? '#ef4444' : (pct >= 40 ? '#f59e0b' : '#22c55e');
    return `<div class="dim-row"><span class="dim-name">${d.n}</span>` +
           `<div class="dim-bar-bg"><div class="dim-bar-fill" style="width:${pct}%;background:${c}"></div></div>` +
           `<span class="dim-score">${v.toFixed(0)}</span></div>`;
  }).join('');

  // Position suggestion
  const pl = document.querySelector('#position-box .position-label');
  if (pl) pl.textContent = sig.position_suggestion || '--';
  if (pl) pl.className = 'position-label ' + (sc >= 58 ? 'long' : (sc <= 42 ? 'short' : 'flat'));
  var posStopEl = document.getElementById('pos-stop');
  if (posStopEl) posStopEl.textContent = sig.stop_loss || '--';
  var posTpEl = document.getElementById('pos-tp');
  if (posTpEl) posTpEl.textContent = sig.take_profit || '--';
}

// ════════════════════════════
//  Backtest Panel
// ════════════════════════════
async function loadBacktest(code) {
  try {
    const data = await api(`/api/backtest/${code}?strategy=${getCurrentStrategy()}`);
    if (!data || !data.backtest) return;

    const bt = data.backtest;
    const setVal = (id, val, fmt) => {
      const el = document.getElementById(id); if (!el) return;
      if (fmt === 'pct') {
        const v = parseFloat(val);
        el.textContent = `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`; el.className = `bt-value ${v >= 0 ? 'positive' : 'negative'}`;
      } else if (fmt === 'float2') { el.textContent = parseFloat(val).toFixed(2); el.className = 'bt-value'; }
      else if (fmt === 'float1') { el.textContent = parseFloat(val).toFixed(1) + '%'; el.className = 'bt-value'; }
      else { el.textContent = val; el.className = 'bt-value'; }
    };

    setVal('bt-total-return', bt.total_return_pct, 'pct');
    setVal('bt-benchmark', bt.benchmark_return_pct, 'pct');
    setVal('bt-excess', bt.excess_return_pct, 'pct');
    setVal('bt-maxdd', bt.max_drawdown_pct, 'float1');
    setVal('bt-sharpe', bt.sharpe_ratio, 'float2');
    setVal('bt-winrate', bt.win_rate, 'float1');
    setVal('bt-plratio', bt.profit_loss_ratio, 'float2');
    setVal('bt-trades', bt.total_trades);

    // Store signal markers for K-line chart rendering
    if (state.stocks[code]) {
      state.stocks[code]._signalMarkers = data.signal_markers || [];
      // Re-render main chart with markers
      renderMainChart();
    }
  } catch (e) { console.error('[Backtest]', e); }
}

// ═════════════════════════════════
//  Guidance Panel (操作指导)
// ═════════════════════════════════
async function loadGuidance(code) {
  try {
    const g = await api(`/api/guidance/${code}`);

    // Position info
    const pos = g.position || {};
    const posEl = document.getElementById('guidance-position');
    
    // Load manual position from state (persisted via backend)
    const manualPos = state.positions[code] || null;
    
    if (manualPos && manualPos.shares > 0) {
      // Use manual position data
      const currentPrice = (g.stock && g.stock.price) || 0;
      const pnlPct = manualPos.cost_price > 0 ? ((currentPrice - manualPos.cost_price) / manualPos.cost_price * 100) : 0;
      const pnlAmt = (currentPrice - manualPos.cost_price) * manualPos.shares;
      const pnlCls = pnlPct >= 0 ? 'positive' : 'negative';
      posEl.innerHTML = [
        '<div class="pos-header">',
        '  <span class="pos-stock">', (g.stock && g.stock.name || ''), '(', code, ')</span>',
        '  <span class="pos-pnl ', pnlCls, '">', (pnlPct >= 0 ? '+' : ''), pnlPct.toFixed(2), '%</span>',
        '  <button class="pos-edit-btn" onclick="showPositionEditor(\'' + code + '\')">✏️</button>',
        '</div>',
        '<div class="pos-detail">',
        '  <span>持仓: <b>', manualPos.shares, '股</b></span>',
        '  <span>成本: <b>¥', parseFloat(manualPos.cost_price).toFixed(3), '</b></span>',
        '  <span>市值: <b>¥', (currentPrice * manualPos.shares).toFixed(0), '</b></span>',
        '  <span>盈亏额: <b class="', pnlCls, '">¥', pnlAmt.toFixed(0), '</b></span>',
        '</div>'
      ].join('');
    } else if (pos.has_position && pos.cost_price != null) {
      // Use backend position data
      var pnlPct = pos.pnl_pct || 0;
      var pnlCls = pnlPct >= 0 ? 'positive' : 'negative';
      posEl.innerHTML = [
        '<div class="pos-header">',
        '  <span class="pos-stock">', (g.stock && g.stock.name || ''), '(', (g.stock && g.stock.code || ''), ')</span>',
        '  <span class="pos-pnl ', pnlCls, '">', (pnlPct >= 0 ? '+' : ''), pnlPct.toFixed(2), '%</span>',
        '  <button class="pos-edit-btn" onclick="showPositionEditor(\'' + code + '\')">✏️</button>',
        '</div>',
        '<div class="pos-detail">',
        '  <span>持仓: <b>', (pos.shares || 0), '股</b></span>',
        '  <span>成本: <b>¥', pos.cost_price.toFixed(3), '</b></span>',
        '  <span>市值: <b>¥', (pos.current_value || 0).toFixed(0), '</b></span>',
        '  <span>盈亏额: <b class="', pnlCls, '">¥', (pos.pnl_amount || 0).toFixed(0), '</b></span>',
        '</div>'
      ].join('');
    } else {
      // No position, show add button
      posEl.innerHTML = [
        '<div class="pos-empty">暂无持仓</div>',
        '<button class="pos-add-btn" onclick="showPositionEditor(\'' + code + '\')">+ 添加持仓</button>'
      ].join('');
    }

    // Key levels
    const lvls = g.levels || {};
    document.getElementById('lvl-resist1').textContent = `阻力1: ¥${lvls.resistance1 || '--'}`;
    document.getElementById('lvl-resist2').textContent = `阻力2: ¥${lvls.resistance2 || '--'}`;
    document.getElementById('lvl-suppt1').textContent = `支撑1: ¥${lvls.support1 || '--'}`;
    document.getElementById('lvl-suppt2').textContent = `支撑2: ¥${lvls.support2 || '--'}`;
    document.getElementById('lvl-stoploss').textContent = `止损: ¥${lvls.stop_loss || '--'}`;
    document.getElementById('lvl-takeprofit').textContent = `止盈: ¥${lvls.take_profit || '--'}`;

    // Technical summary
    const tech = g.technicals || {};
    var trendMap = {'up':'多头','down':'空头','sideways':'震荡'};
    var macdMap = {'bullish':'多','bearish':'空','neutral':'平'};
    document.getElementById('tech-summary').innerHTML = [
      '<span class="tech-badge ' + (tech.ma_trend || '') + '">趋势: ' + (trendMap[tech.ma_trend] || '--') + '</span>',
      '<span class="tech-badge ' + (tech.macd_direction || '') + '">MACD: ' + (macdMap[tech.macd_direction] || '--') + '</span>',
      '<span class="tech-badge">RSI: ' + (tech.rsi || '--') + '</span>',
      '<span class="tech-badge">波动率: ' + (tech.volatility_pct || '--') + '%</span>',
    ].join('');

    // Intraday guidance items
    const intraItems = (g.intraday_guidance || []).map(item => {
      const iconMap = { warning:'⚠️', opportunity:'🔥', bullish:'📈', bearish:'📉', caution:'⚡',
                        discipline:'📋', oversold:'🟢', overbought:'🔴', neutral:'⚪' };
      return `
        <div class="guide-item guide-${item.level}">
          <div class="guide-title">${iconMap[item.level] || '●'} ${item.title}</div>
          <div class="guide-desc">${item.desc.replace(/\n/g, '<br/>')}</div>
          <div class="guide-action">${actionLabel(item.action)}</div>
        </div>`;
    }).join('');
    document.getElementById('intra-guidance-list').innerHTML = intraItems || '<div class="guide-item guide-neutral"><div class="guide-desc">等待数据...</div></div>';

    // Daily guidance items
    const dailyItems = (g.daily_guidance || []).map(item => `
      <div class="guide-item guide-${item.level}">
        <div class="guide-title">${item.title} <span class="guide-horizon">${horizonLabel(item.horizon)}</span></div>
        <div class="guide-desc">${item.desc.replace(/\n/g, '<br/>')}</div>
      </div>
    `).join('');
    document.getElementById('daily-guidance-list').innerHTML = dailyItems || '';

  } catch (e) { console.error('[Guidance]', e); }
}

function actionLabel(action) {
  const map = {
    hold_or_wait: '→ 观望持有', buy_back_soon: '⏰ 尽快回买', buy_dip: '📥 回调加仓',
    sell_rally: '📤 反弹减仓', intraday_t_positive: '🔄 正T操作',
    reverse_t_discipline: '📋 反T纪律（严格执行）', wait_bounce: '⏳ 等待反弹',
    take_profit_partial: '💰 部分止盈', hold: '➡️ 持有不动',
  };
  return map[action] || action;
}

function horizonLabel(h) {
  const map = { next_2_days: '近两日', t_plus_zero: '隔日T+0' };
  return map[h] || h || '';
}

// ════════════════════════════
//  Connection Status
// ════════════════════════════
function setConnectionStatus(status) {
  state.connected = status === 'connected';
  const dot = document.querySelector('.status-dot');
  const text = document.getElementById('status-text');
  dot.classList.remove('connected', 'error');
  if (status === 'connected') { dot.classList.add('connected'); text.textContent = '已连接'; }
  else if (status === 'error') { dot.classList.add('error'); text.textContent = '连接失败'; }
  else { text.textContent = '连接中...'; }
}
function showError(msg) {
  document.getElementById('loading-text').textContent = msg;
  document.getElementById('status-text').textContent = msg;
  setConnectionStatus('error');
  // 确保遮罩隐藏，让用户能看到 UI
  const overlay = document.getElementById('loading-overlay');
  if (overlay) overlay.classList.add('hidden');
}

function showToast(msg, duration) {
  duration = duration || 2500;
  let t = document.getElementById('toast');
  if (!t) {
    t = document.createElement('div');
    t.id = 'toast';
    t.style.cssText = 'position:fixed;top:18px;left:50%;transform:translateX(-50%);' +
      'background:rgba(30,30,46,.92);color:#e2e8f0;padding:8px 22px;border-radius:8px;' +
      'font-size:13px;z-index:9999;pointer-events:none;opacity:0;transition:opacity .25s;' +
      'border:1px solid rgba(139,92,246,.3);backdrop-filter:blur(6px);';
    document.body.appendChild(t);
  }
  t.textContent = msg;
  t.style.opacity = '1';
  clearTimeout(t._timer);
  t._timer = setTimeout(function() { t.style.opacity = '0'; }, duration);
}

// ════════════════════════════════════════════════════════
//  Stock Pool Management: Search / Add / Remove / Context Menu
// ════════════════════════════════════════════════════════

let _searchTimer = null;
let _contextMenuCode = null;

function bindStockPoolEvents() {
  const input = document.getElementById('stock-search-input');
  const dropdown = document.getElementById('search-dropdown');

  // Input: debounce search
  input.addEventListener('input', () => {
    clearTimeout(_searchTimer);
    const q = input.value.trim();
    if (!q) { dropdown.style.display = 'none'; return; }
    _searchTimer = setTimeout(() => doSearch(q), 300);
  });

  // Enter key triggers search
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      clearTimeout(_searchTimer);
      doSearch(input.value.trim());
    } else if (e.key === 'Escape') {
      dropdown.style.display = 'none';
      input.blur();
    }
  });

  // Search button
  document.getElementById('btn-search').addEventListener('click', () => {
    doSearch(input.value.trim());
  });

  // Click outside closes dropdown & context menu
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.sidebar-search') && !e.target.closest('.search-dropdown')) {
      dropdown.style.display = 'none';
    }
    const menu = document.getElementById('stock-context-menu');
    if (!e.target.closest('.context-menu') && !e.target.closest('.stock-item')) {
      menu.style.display = 'none';
    }
  });

  // Context menu: delete
  document.getElementById('ctx-delete').addEventListener('click', () => {
    document.getElementById('stock-context-menu').style.display = 'none';
    if (_contextMenuCode) removeStock(_contextMenuCode);
  });

  // Delete button click (event delegation on #stock-list) — WKWebView doesn't support contextmenu!
  document.getElementById('stock-list').addEventListener('click', (e) => {
    const btn = e.target.closest('.btn-delete-stock');
    if (btn) {
      e.stopPropagation();
      const code = btn.dataset.code;
      removeStock(code);
    }
  });
}

async function doSearch(q) {
  const dropdown = document.getElementById('search-dropdown');
  if (!q) { dropdown.style.display = 'none'; return; }

  // Position dropdown to the right of the sidebar
  const input = document.getElementById('stock-search-input');
  const rect = input.getBoundingClientRect();
  const winW = window.innerWidth;
  const dropW = Math.min(300, winW - rect.right - 8);
  dropdown.style.left = (rect.right + 4) + 'px';
  dropdown.style.top = (rect.top - 2) + 'px';
  dropdown.style.width = dropW + 'px';
  dropdown.style.maxWidth = '360px';

  dropdown.innerHTML = '<div class="search-loading">搜索中...</div>';
  dropdown.style.display = 'block';

  try {
    const data = await api('/api/search_stock?q=' + encodeURIComponent(q));
    const results = data.results || [];
    if (results.length === 0) {
      dropdown.innerHTML = '<div class="search-empty">未找到匹配的A股</div>';
      return;
    }
    const existing = new Set(Object.keys(state.stocks));
    dropdown.innerHTML = results.map(r => {
      const added = existing.has(r.code);
      return `<div class="search-result-item" data-code="${r.code}" data-name="${r.name}">
        <span class="search-result-code">${r.code}</span>
        <span class="search-result-name">${r.name}${added ? ' (已添加)' : ''}</span>
        <span class="search-result-add">${added ? '✓' : '+'}</span>
      </div>`;
    }).join('');

    dropdown.querySelectorAll('.search-result-item').forEach(el => {
      el.addEventListener('click', () => {
        const code = el.dataset.code;
        const name = el.dataset.name;
        if (existing.has(code)) {
          dropdown.style.display = 'none';
          selectStock(code);
          return;
        }
        addStock(code, name);
      });
    });
  } catch (e) {
    dropdown.innerHTML = '<div class="search-empty">搜索失败: ' + e.message + '</div>';
  }
}

async function addStock(code, name) {
  const dropdown = document.getElementById('search-dropdown');
  dropdown.innerHTML = '<div class="search-loading">正在拉取 ' + code + ' 数据...</div>';
  try {
    const data = await api('/api/add_stock', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, name }),
    });
    // api() throws on HTTP error, so reaching here means success
    dropdown.style.display = 'none';
    document.getElementById('stock-search-input').value = '';
    await loadData();
    selectStock(code);
  } catch (e) {
    dropdown.innerHTML = '<div class="search-empty">添加失败: ' + e.message + '</div>';
  }
}

async function removeStock(code) {
  const stock = state.stocks[code];
  const name = stock ? stock.name : code;
  console.log('[removeStock] Attempting to remove:', code, name);
  try {
    await api('/api/remove_stock/' + code, { method: 'DELETE' });
    // api() throws on HTTP error, so reaching here means success
    showToast('已删除 ' + name + '(' + code + ')');
    delete state.stocks[code];
    await loadData();
    if (state.activeCode === code) {
      const codes = Object.keys(state.stocks);
      if (codes.length > 0) selectStock(codes[0]);
    } else {
      renderStockList();
    }
  } catch (e) {
    console.error('[removeStock] Error:', e);
    alert('删除失败: ' + e.message);
  }
}

function showContextMenu(x, y) {
  const menu = document.getElementById('stock-context-menu');
  // Adjust position so it doesn't go off-screen
  const rect = { width: 160, height: 44 };
  const winW = window.innerWidth, winH = window.innerHeight;
  menu.style.left = Math.min(x, winW - rect.width - 4) + 'px';
  menu.style.top = Math.min(y, winH - rect.height - 4) + 'px';
  menu.style.display = 'block';
}

// ── Boot ──
document.addEventListener('DOMContentLoaded', () => { init().catch(e => { console.error('[Init Error]', e); alert('初始化错误: ' + e.message); }); });

// ════════════════════════════════════════════════════════
//  Intraday Chart & Replay
// ════════════════════════════════════════════════════════

async function fetchIntradayData(code, startTime, endTime) {
  let path = "/api/intraday/" + code;
  if (startTime && endTime) path += "?start=" + startTime + "&end=" + endTime;
  try {
    const data = await api(path);
    if (data && data.minutes && data.minutes.length > 0) {
      state.intradayData = data;
      return data;
    }
    return null;
  } catch (e) {
    console.error("[Intraday] fetch failed:", e);
    return null;
  }
}

function renderIntradayChart(minutes, replayIdx) {
  var el = document.getElementById("intraday-chart");
  if (!el) return;
  if (!minutes || minutes.length === 0) {
    el.innerHTML = '<div style="color:var(--text-muted);text-align:center;padding:40px;">暂无分时数据（非交易时段）</div>';
    return;
  }
  var displayMinutes = minutes;
  if (replayIdx !== null && replayIdx < minutes.length) {
    displayMinutes = minutes.slice(0, replayIdx + 1);
  }
  var times = displayMinutes.map(function(m) { return m.time; });
  var prices = displayMinutes.map(function(m) { return m.price; });
  var avgPrices = displayMinutes.map(function(m) { return m.avg; });
  var volumes = displayMinutes.map(function(m) { return m.volume; });
  var openPrice = minutes[0].price;
  var chart = state.charts.intraday;
  if (!chart) { chart = echarts.init(el); state.charts.intraday = chart; }
  var lastPrice = prices[prices.length - 1];
  var lineColor = lastPrice >= openPrice ? "#ef4444" : "#22c55e";
  var option = {
    backgroundColor: "#0f1720",
    grid: [{ left: 60, right: 30, top: 20, height: "65%" }, { left: 60, right: 30, top: "72%", height: "22%" }],
    xAxis: [
      { type: "category", data: times, gridIndex: 0, axisLine: { lineStyle: { color: "#1e293b" } }, axisLabel: { color: "#64748b", fontSize: 10, interval: 29 }, axisTick: { show: false } },
      { type: "category", data: times, gridIndex: 1, axisLine: { lineStyle: { color: "#1e293b" } }, axisLabel: { color: "#64748b", fontSize: 10, interval: 29 }, axisTick: { show: false } }
    ],
    yAxis: [
      { type: "value", gridIndex: 0, scale: true, splitLine: { lineStyle: { color: "#1a2332", type: "dashed" } }, axisLabel: { color: "#64748b", fontSize: 10, formatter: function(v) { return v.toFixed(2); } }, axisLine: { show: false } },
      { type: "value", gridIndex: 1, scale: true, splitLine: { lineStyle: { color: "#1a2332", type: "dashed" } }, axisLabel: { color: "#64748b", fontSize: 10, formatter: function(v) { return (v/10000).toFixed(0) + "万"; } }, axisLine: { show: false } }
    ],
    series: [
      { name: "价格", type: "line", data: prices, xAxisIndex: 0, yAxisIndex: 0, symbol: "none", smooth: true, lineStyle: { color: lineColor, width: 1.5 },
        areaStyle: { color: { type: "linear", x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: lineColor === "#ef4444" ? "rgba(239,68,68,0.15)" : "rgba(34,197,94,0.15)" }, { offset: 1, color: "rgba(0,0,0,0)" }] } } },
      { name: "均价", type: "line", data: avgPrices, xAxisIndex: 0, yAxisIndex: 0, symbol: "none", smooth: true, lineStyle: { color: "#f59e0b", width: 1, type: "dashed" } },
      { name: "开盘", type: "line", data: times.map(function() { return openPrice; }), xAxisIndex: 0, yAxisIndex: 0, symbol: "none", lineStyle: { color: "#64748b", width: 1, type: "dotted", opacity: 0.5 } },
      { name: "成交量", type: "bar", data: volumes.map(function(v, i) { return { value: v, itemStyle: { color: prices[i] >= openPrice ? "rgba(239,68,68,0.5)" : "rgba(34,197,94,0.5)" } }; }), xAxisIndex: 1, yAxisIndex: 1, barWidth: "60%" }
    ],
    tooltip: { trigger: "axis", backgroundColor: "#1a2332", borderColor: "#334155", textStyle: { color: "#e2e8f0", fontSize: 11 },
      formatter: function(params) {
        var idx = params[0].dataIndex; var m = displayMinutes[idx];
        if (!m) return "";
        var chg = ((m.price - openPrice) / openPrice * 100).toFixed(2);
        return "<b>" + m.time + "</b><br/>价格: " + m.price.toFixed(2) + " (" + chg + "%)<br/>成交量: " + (m.volume/10000).toFixed(2) + "万手<br/>均价: " + m.avg.toFixed(2);
      }
    }
  };
  chart.setOption(option, true);
  if (displayMinutes.length > 0) {
    var last = displayMinutes[displayMinutes.length - 1];
    var priceEl = document.querySelector("#metric-price .metric-value");
    var chgEl = document.querySelector("#metric-price .metric-change");
    if (priceEl) priceEl.textContent = last.price.toFixed(2);
    if (chgEl) { var chg = ((last.price - openPrice) / openPrice * 100).toFixed(2); chgEl.textContent = (chg >= 0 ? "+" : "") + chg + "%"; chgEl.className = "metric-change " + (chg >= 0 ? "up" : "down"); }
  }
}

function startReplay(startTime, endTime) {
  stopReplay();
  fetchIntradayData(state.activeCode, startTime, endTime).then(function(data) {
    if (!data || !data.minutes || data.minutes.length === 0) { console.warn("[Replay] No data"); return; }
    state.intradayData = data; state.replayIndex = 0; state.isReplaying = true;
    var btn = document.getElementById("btn-replay-play");
    if (btn) { btn.textContent = "⏸"; btn.classList.add("active"); }
    var slider = document.getElementById("replay-slider");
    if (slider) { slider.max = data.minutes.length - 1; slider.value = 0; }
    renderIntradayChart(data.minutes, 0); updateReplayTimeLabel(0);
    var delay = Math.max(50, 60000 / state.replaySpeed / 60);
    state.replayTimer = setInterval(function() {
      state.replayIndex++;
      if (state.replayIndex >= data.minutes.length) { stopReplay(); return; }
      renderIntradayChart(data.minutes, state.replayIndex); updateReplayTimeLabel(state.replayIndex);
      var sl = document.getElementById("replay-slider"); if (sl) sl.value = state.replayIndex;
    }, delay);
  });
}

function stopReplay() {
  state.isReplaying = false;
  if (state.replayTimer) { clearInterval(state.replayTimer); state.replayTimer = null; }
  var btn = document.getElementById("btn-replay-play");
  if (btn) { btn.textContent = "▶"; btn.classList.remove("active"); }
}

function updateReplayTimeLabel(idx) {
  var label = document.getElementById("replay-time-label");
  if (!label || !state.intradayData || !state.intradayData.minutes) return;
  var m = state.intradayData.minutes[Math.min(idx, state.intradayData.minutes.length - 1)];
  if (m) label.textContent = m.time;
}

function resetReplay() {
  stopReplay(); state.replayIndex = 0;
  if (state.intradayData && state.intradayData.minutes) {
    renderIntradayChart(state.intradayData.minutes, 0); updateReplayTimeLabel(0);
    var slider = document.getElementById("replay-slider"); if (slider) slider.value = 0;
  }
}

function switchChartTab(tab) {
  state.activeChart = tab;
  document.querySelectorAll(".chart-tab").forEach(function(t) { t.classList.toggle("active", t.dataset.chart === tab); });
  var dc = document.getElementById("daily-controls"); var ic = document.getElementById("intraday-controls");
  var mc = document.getElementById("main-chart"); var iw = document.getElementById("intraday-chart-wrapper");
  if (dc) dc.style.display = tab === "daily" ? "" : "none";
  if (ic) ic.style.display = tab === "intraday" ? "" : "none";
  if (mc) mc.style.display = tab === "daily" ? "" : "none";
  if (iw) iw.style.display = tab === "intraday" ? "" : "none";
  if (tab === "intraday" && state.activeCode) {
    fetchIntradayData(state.activeCode).then(function(data) {
      if (data && data.minutes && data.minutes.length > 0) { state.intradayData = data; renderIntradayChart(data.minutes); var slider = document.getElementById("replay-slider"); if (slider) slider.max = data.minutes.length - 1; updateReplayTimeLabel(data.minutes.length - 1); }
    });
  }
}

function bindIntradayEvents() {
  document.querySelectorAll(".chart-tab").forEach(function(tab) { tab.addEventListener("click", function() { switchChartTab(tab.dataset.chart); }); });
  var playBtn = document.getElementById("btn-replay-play");
  if (playBtn) playBtn.addEventListener("click", function() {
    if (state.isReplaying) { stopReplay(); return; }
    if (state.intradayData && state.intradayData.minutes) {
      state.replayIndex = 0; state.isReplaying = true; playBtn.textContent = "⏸"; playBtn.classList.add("active");
      var data = state.intradayData; var delay = Math.max(50, 60000 / state.replaySpeed / 60);
      state.replayTimer = setInterval(function() {
        state.replayIndex++;
        if (state.replayIndex >= data.minutes.length) { stopReplay(); return; }
        renderIntradayChart(data.minutes, state.replayIndex); updateReplayTimeLabel(state.replayIndex);
        var sl = document.getElementById("replay-slider"); if (sl) sl.value = state.replayIndex;
      }, delay);
    } else if (state.activeCode) { startReplay("0930", "0940"); }
  });
  var resetBtn = document.getElementById("btn-replay-reset");
  if (resetBtn) resetBtn.addEventListener("click", resetReplay);
  var slider = document.getElementById("replay-slider");
  if (slider) slider.addEventListener("input", function(e) {
    var idx = parseInt(e.target.value); state.replayIndex = idx;
    if (state.intradayData && state.intradayData.minutes) { renderIntradayChart(state.intradayData.minutes, idx); updateReplayTimeLabel(idx); }
  });
  var speedBtn = document.getElementById("btn-replay-speed");
  if (speedBtn) speedBtn.addEventListener("click", function() {
    var idx = state.replaySpeeds.indexOf(state.replaySpeed);
    state.replaySpeed = state.replaySpeeds[(idx + 1) % state.replaySpeeds.length];
    var label = document.getElementById("replay-speed-label"); if (label) label.textContent = state.replaySpeed + "x";
    if (state.isReplaying && state.intradayData) {
      stopReplay(); state.isReplaying = true;
      var data = state.intradayData; var playBtn = document.getElementById("btn-replay-play");
      if (playBtn) { playBtn.textContent = "⏸"; playBtn.classList.add("active"); }
      var delay = Math.max(50, 60000 / state.replaySpeed / 60);
      state.replayTimer = setInterval(function() {
        state.replayIndex++;
        if (state.replayIndex >= data.minutes.length) { stopReplay(); return; }
        renderIntradayChart(data.minutes, state.replayIndex); updateReplayTimeLabel(state.replayIndex);
        var sl = document.getElementById("replay-slider"); if (sl) sl.value = state.replayIndex;
      }, delay);
    }
  });
  var btn930940 = document.getElementById("btn-replay-930940");
  if (btn930940) btn930940.addEventListener("click", function() { if (state.activeCode) startReplay("0930", "0940"); });
  var btn9301030 = document.getElementById("btn-replay-9301030");
  if (btn9301030) btn9301030.addEventListener("click", function() { if (state.activeCode) startReplay("0930", "1030"); });
  var btnToday = document.getElementById("btn-replay-today");
  if (btnToday) btnToday.addEventListener("click", function() {
    if (state.activeCode) { stopReplay(); fetchIntradayData(state.activeCode).then(function(data) { if (data && data.minutes) { state.intradayData = data; renderIntradayChart(data.minutes); var slider = document.getElementById("replay-slider"); if (slider) slider.max = data.minutes.length - 1; updateReplayTimeLabel(data.minutes.length - 1); } }); }
  });
}

// ═════════════════════════════════
// ── LocalStorage → 后端迁移（一次性） ──
async function migrateLocalStoragePositions() {
  const keys = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && k.startsWith('position_')) keys.push(k);
  }
  if (keys.length === 0) return;
  console.log('[Migrate] 发现', keys.length, '条本地持仓，开始迁移...');
  let migrated = 0;
  for (const k of keys) {
    try {
      const code = k.replace('position_', '');
      const val = JSON.parse(localStorage.getItem(k));
      if (val && val.shares > 0 && val.cost_price != 0) {
        await api('/api/positions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, shares: val.shares, cost_price: val.cost_price })
        });
        migrated++;
        console.log('[Migrate] ✅', code, val.shares, '股 @', val.cost_price);
      }
      localStorage.removeItem(k);
    } catch (e) {
      console.warn('[Migrate] ❌', k, e.message);
    }
  }
  if (migrated > 0) showToast('本地持仓已迁移到服务器（' + migrated + '条）');
  console.log('[Migrate] 完成，共迁移', migrated, '条');
}

//  Position Editor (手动输入持仓)
// ═════════════════════════════════
function showPositionEditor(code) {
  const posEl = document.getElementById('guidance-position');
  const manualPos = state.positions[code] || null;
  const shares = manualPos ? manualPos.shares : '';
  const cost = manualPos ? manualPos.cost_price : '';
  
  posEl.innerHTML = [
    '<div class="pos-editor">',
    '  <div class="pos-editor-title">', (state.stocks[code] && state.stocks[code].name || ''), '(', code, ') - 持仓编辑</div>',
    '  <div class="pos-editor-form">',
    '    <label>持仓数量（股）:<br><input type="number" id="pos-shares" value="', shares, '" placeholder="如: 1000" min="0" step="100"></label>',
    '    <label>成本价（元，可负数）:<br><input type="number" id="pos-cost" value="', cost, '" placeholder="如: 12.345 或 -3.210" step="0.001"></label>',
    '    <div class="pos-editor-btns">',
    '      <button class="pos-save-btn" onclick="savePosition(\'' + code + '\')">保存</button>',
    '      <button class="pos-cancel-btn" onclick="cancelPositionEdit(\'' + code + '\')">取消</button>',
    '      <button class="pos-clear-btn" onclick="clearPosition(\'' + code + '\')">清空</button>',
    '    </div>',
    '  </div>',
    '</div>'
  ].join('');
}

async function savePosition(code) {
  const shares = parseInt(document.getElementById('pos-shares').value) || 0;
  const cost = parseFloat(document.getElementById('pos-cost').value);
  if (!Number.isFinite(cost)) cost = 0;

  if (shares <= 0 || cost === 0) {
    showToast('请输入有效的持仓数量和成本价（成本价可以为负）');
    return;
  }
  
  try {
    const data = await api('/api/positions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, shares, cost_price: cost })
    });
    state.positions = data.positions || {};
    showToast('持仓信息已保存');
    loadGuidance(code);
  } catch (e) {
    showToast('保存失败: ' + e.message);
  }
}

function cancelPositionEdit(code) {
  loadGuidance(code);
}

async function clearPosition(code) {
  try {
    const data = await api(`/api/positions/${code}`, { method: 'DELETE' });
    state.positions = data.positions || {};
    showToast('持仓信息已清空');
    loadGuidance(code);
  } catch (e) {
    showToast('清空失败: ' + e.message);
  }
}
