/* ============================================================
   pages.js —— 6 个页面的渲染与交互逻辑（已接入真实 REST API）
   优先调用 ApiClient 获取后端 SQLite 数据；服务不可用时自动降级到
   mock-data.js，保证完全离线也能演示。
   ============================================================ */
(function (global) {
  'use strict';

  const M = global.TrafficMock;
  const C = global.Charts;
  const S = global.Shell;
  const TM = global.TrafficMap;
  const A = global.ApiClient;
  const DEMO_DATE = M.demoDate;
  const LEVEL_LABEL = { smooth: '畅通', slow: '缓行', jam: '拥堵', heavy: '严重拥堵', insufficient: '数据不足' };
  const AGG = ['smooth', 'slow', 'jam', 'heavy'].map(function (k) {
    return Object.assign({ key: k }, M.levelOf(k === 'smooth' ? 1.1 : k === 'slow' ? 1.5 : k === 'jam' ? 2.1 : 2.9));
  });

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function avg(arr, key) {
    return arr.reduce(function (s, x) { return s + x[key]; }, 0) / (arr.length || 1);
  }
  function setApiStatus(online) {
    const el = document.getElementById('api-status');
    if (!el) return;
    el.className = 'badge ' + (online ? 'badge-smooth' : 'badge-slow');
    el.textContent = online ? '● 已连接 REST API' : '● 离线演示（合成数据）';
  }
  // 统一取数：先 API，失败回退本地合成数据
  async function fetchOr(apiFn, fallbackFn) {
    try {
      const data = await apiFn();
      setApiStatus(true);
      return data;
    } catch (e) {
      setApiStatus(false);
      return fallbackFn();
    }
  }

  /* ============================================================
     1. 态势大屏（大屏入口）
     ============================================================ */
  function initDashboard() {
    S.startClock(document.getElementById('clock'));
    let currentHour = 8;
    const hourSelect = document.getElementById('screen-hour');
    for (let h = 0; h < 24; h++) {
      const opt = document.createElement('option');
      opt.value = h;
      opt.textContent = S.hourLabel(h) + (h === 8 ? '（早高峰）' : h === 18 ? '（晚高峰）' : '');
      hourSelect.appendChild(opt);
    }
    hourSelect.value = currentHour;

    async function render() {
      const mapRows = await fetchOr(
        function () { return A.map(currentHour); },
        function () { return M.metricsForHour(DEMO_DATE, currentHour); }
      );
      const data = A.getMode() === 'api' ? A.normalizeMap(mapRows) : mapRows;
      const trend = await fetchOr(
        function () { return A.trend().then(A.normalizeTrend); },
        function () { return M.cityTrend(DEMO_DATE); }
      );

      const avgTpi = avg(data, 'tpi');
      const avgSpeed = avg(data, 'avgSpeed');
      const jamRows = data.slice().sort(function (a, b) { return b.tpi - a.tpi; });
      const jamCount = jamRows.filter(function (r) { return r.level === 'jam' || r.level === 'heavy'; }).length;
      const samples = data.reduce(function (s, r) { return s + r.sampleCount; }, 0);

      document.getElementById('kpi-tpi').textContent = avgTpi.toFixed(2);
      document.getElementById('kpi-speed').textContent = avgSpeed.toFixed(1);
      document.getElementById('kpi-jam').textContent = jamCount;
      document.getElementById('kpi-samples').textContent = samples.toLocaleString();
      document.getElementById('screen-time-note').textContent =
        '演示日期 ' + DEMO_DATE + ' · ' + S.hourLabel(currentHour) + ' · ' +
        (A.getMode() === 'api' ? 'REST API 实时查询' : '离线合成数据');

      TM.render('#screen-map', data, function (hit) {
        document.getElementById('map-tip').textContent =
          hit.name + ' · TPI ' + hit.tpi + ' · 均速 ' + hit.avgSpeed + ' km/h · ' + hit.levelLabel;
        TM.focusSegment(hit);
      });

      const rankHost = document.getElementById('rank-list');
      rankHost.innerHTML = jamRows.slice(0, 8).map(function (r, i) {
        const pct = Math.min(100, r.tpi / 3.4 * 100);
        return '<div class="rank-row" data-seg="' + r.id + '" style="cursor:pointer">' +
          '<span class="rank-no ' + (i < 3 ? 'top' : '') + '">' + (i + 1) + '</span>' +
          '<div><div class="rank-name">' + esc(r.name) + '</div>' +
          '<div class="rank-track"><span style="width:' + pct.toFixed(0) + '%;background:' + r.levelColor + '"></span></div></div>' +
          '<span class="rank-val" style="color:' + r.levelColor + '">' + r.tpi.toFixed(2) + '</span></div>';
      }).join('');
      rankHost.querySelectorAll('[data-seg]').forEach(function (el) {
        el.addEventListener('click', function () {
          const hit = data.find(function (x) { return x.id === el.dataset.seg; });
          if (hit) { document.getElementById('map-tip').textContent = hit.name + ' · TPI ' + hit.tpi; TM.focusSegment(hit); }
        });
      });

      C.line(document.getElementById('chart-trend'), {
        labels: trend.map(function (r) { return S.hourLabel(r.hour); }),
        series: [{ name: '全网平均拥堵指数', values: trend.map(function (r) { return r.avgTpi; }), color: '#22d3ee' }],
        unit: '', height: 210, min: 1, decimals: 2
      });

      const counts = AGG.map(function (lv) {
        return { label: lv.label, color: lv.color, value: data.filter(function (r) { return r.level === lv.key; }).length };
      });
      C.donut(document.getElementById('chart-level'), { items: counts, centerLabel: '路段总数', centerValue: data.length });

      const bridges = data.filter(function (r) { return r.name.indexOf('跨江') !== -1; })
        .sort(function (a, b) { return b.tpi - a.tpi; });
      C.hbar(document.getElementById('chart-bridge'), {
        items: bridges.map(function (r) { return { label: r.name, value: r.tpi, color: r.levelColor }; }),
        unit: ' (TPI)', max: 3.4, decimals: 2
      });

      const alarms = jamRows.filter(function (r) { return r.level === 'jam' || r.level === 'heavy'; }).slice(0, 5);
      document.getElementById('alarm-list').innerHTML = alarms.length
        ? alarms.map(function (r) {
            return '<div class="small" style="padding:6px 0;border-bottom:1px solid var(--border)">' +
              '<span class="dot dot-' + r.level + '"></span>' + esc(r.name) +
              '<span class="muted" style="float:right">TPI ' + r.tpi.toFixed(2) + '</span></div>';
          }).join('')
        : '<div class="small muted">当前时段无超阈值告警</div>';
    }

    hourSelect.addEventListener('change', function () { currentHour = Number(hourSelect.value); render(); });
    render();
  }

  /* ============================================================
     2. 路段查询
     ============================================================ */
  function initRoadQuery() {
    const content = S.mountWorkbench('road-query', '路段查询', '按时间、行政区与道路等级筛选路段，查看小时级指标与趋势');
    const hours = [8, 12, 18, 21];
    content.innerHTML =
      '<div class="panel"><div class="panel-body"><div class="filter-bar">' +
      '  <label>时段</label><select class="select" id="q-hour">' + hours.map(function (h) {
           return '<option value="' + h + '"' + (h === 8 ? ' selected' : '') + '>' + S.hourLabel(h) + '</option>'; }).join('') + '</select>' +
      '  <label>行政区</label><select class="select" id="q-district"><option value="">全部</option></select>' +
      '  <label>道路等级</label><select class="select" id="q-class"><option value="">全部</option><option>快速路</option><option>主干道</option></select>' +
      '  <label>关键词</label><input class="input" id="q-key" placeholder="路段名称 / 编号" style="min-width:180px">' +
      '  <button class="btn btn-primary" id="q-reset">重置</button>' +
      '</div></div></div>' +
      '<div class="wb-grid-2 mt-16">' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">路网拥堵分布</h3><span class="panel-sub">点击着色路段查看详情</span></div>' +
      '    <div class="panel-body"><div id="q-map" class="map-stage" style="height:400px"></div><div id="q-map-tip" class="small muted" style="margin-top:8px">提示：点击地图路段或下方表格行查看指标详情。</div></div></div>' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">路段指标详情</h3><span id="q-detail-badge"></span></div>' +
      '    <div class="panel-body" id="q-detail"></div></div>' +
      '</div>' +
      '<div class="panel mt-16"><div class="panel-head"><h3 class="panel-title">筛选结果</h3><span class="panel-sub" id="q-count"></span></div>' +
      '  <div class="table-wrap"><table class="data-table"><thead><tr><th>编号</th><th>路段名称</th><th>行政区</th><th>等级</th>' +
      '  <th class="num">长度(km)</th><th class="num">平均速度</th><th class="num">TPI</th><th class="num">旅行时间(s)</th><th>状态</th></tr></thead>' +
      '  <tbody id="q-tbody"></tbody></table></div></div>';

    const districts = Array.from(new Set(M.segments.map(function (s) { return s.district.split('/')[0]; })));
    document.getElementById('q-district').innerHTML += districts.map(function (d) { return '<option>' + d + '</option>'; }).join('');
    let selectedId = 'NC-001';
    let allData = [];

    async function render() {
      const h = Number(document.getElementById('q-hour').value);
      const mapRows = await fetchOr(
        function () { return A.map(h); },
        function () { return M.metricsForHour(DEMO_DATE, h); }
      );
      allData = A.getMode() === 'api' ? A.normalizeMap(mapRows) : mapRows;

      const district = document.getElementById('q-district').value;
      const cls = document.getElementById('q-class').value;
      const key = document.getElementById('q-key').value.trim().toLowerCase();
      const rows = allData.filter(function (r) {
        return (!district || r.district.indexOf(district) !== -1) &&
               (!cls || r.roadClass === cls) &&
               (!key || r.name.toLowerCase().indexOf(key) !== -1 || r.id.toLowerCase().indexOf(key) !== -1);
      });
      document.getElementById('q-count').textContent =
        '共 ' + rows.length + ' 条 · ' + DEMO_DATE + ' ' + S.hourLabel(h) +
        ' · ' + (A.getMode() === 'api' ? 'REST API' : '离线合成数据');
      document.getElementById('q-tbody').innerHTML = rows.map(function (r) {
        return '<tr class="clickable ' + (r.id === selectedId ? 'selected' : '') + '" data-id="' + r.id + '">' +
          '<td class="mono">' + r.id + '</td><td>' + esc(r.name) + '</td><td>' + esc(r.district) + '</td><td>' + r.roadClass + '</td>' +
          '<td class="num">' + Number(r.lengthKm).toFixed(1) + '</td><td class="num">' + Number(r.avgSpeed).toFixed(1) + '</td>' +
          '<td class="num" style="color:' + r.levelColor + ';font-weight:700">' + Number(r.tpi).toFixed(2) + '</td>' +
          '<td class="num">' + r.travelTimeS + '</td><td>' + S.badge(M.levelOf(r.tpi)) + '</td></tr>';
      }).join('') || '<tr><td colspan="9" class="muted" style="text-align:center;padding:24px">无匹配路段</td></tr>';

      document.querySelectorAll('#q-tbody tr[data-id]').forEach(function (tr) {
        tr.addEventListener('click', function () {
          selectedId = tr.dataset.id;
          render();
          const hit = allData.find(function (x) { return x.id === selectedId; });
          if (hit) { TM.focusSegment(hit); document.getElementById('q-map-tip').textContent = hit.name + ' · TPI ' + hit.tpi; }
        });
      });
      TM.render('#q-map', allData, function (hit) {
        selectedId = hit.id;
        render();
        document.getElementById('q-map-tip').textContent = hit.name + ' · TPI ' + hit.tpi + ' · ' + hit.levelLabel;
      });

      const detail = allData.find(function (x) { return x.id === selectedId; }) || allData[0];
      if (!detail) return;
      const info = M.levelOf(detail.tpi);
      document.getElementById('q-detail-badge').innerHTML = S.badge(info);
      document.getElementById('q-detail').innerHTML =
        '<div style="font-size:17px;font-weight:700;margin-bottom:4px">' + esc(detail.name) + '</div>' +
        '<div class="small muted">' + detail.id + ' · ' + detail.district + ' · ' + detail.roadClass + ' · 长度 ' + detail.lengthKm + ' km</div>' +
        '<div class="kpi-grid" style="grid-template-columns:repeat(2,1fr);margin-top:14px">' +
        '  <div class="panel panel-body"><div class="kpi-label">平均速度</div><div class="kpi-value" style="font-size:22px">' + detail.avgSpeed + '<span class="kpi-unit">km/h</span></div><div class="kpi-foot">自由流速度 ' + detail.freeSpeed + ' km/h</div></div>' +
        '  <div class="panel panel-body"><div class="kpi-label">拥堵指数 TPI</div><div class="kpi-value" style="font-size:22px;color:' + detail.levelColor + '">' + detail.tpi + '</div><div class="kpi-foot">' + detail.levelLabel + ' · 限时 ' + detail.speedLimit + ' km/h</div></div>' +
        '</div>' +
        '<div class="small muted" style="margin:14px 0 6px">24 小时拥堵指数变化（' + DEMO_DATE + '）</div>' +
        '<div id="q-detail-chart" class="chart-box"></div>' +
        '<div class="small muted" style="margin-top:8px">主要通勤方向：' + detail.direction + ' · 有效样本 ' + detail.sampleCount + ' 条</div>';

      // 详情 24h 曲线：优先使用 API 的小时级明细
      const hourlyRows = await fetchOr(
        function () { return A.hourly('?segment_id=' + encodeURIComponent(detail.id)); },
        function () { return null; }
      );
      let labels, values;
      if (Array.isArray(hourlyRows) && hourlyRows.length) {
        labels = hourlyRows.map(function (r) { return S.hourLabel(r.stat_hour); });
        values = hourlyRows.map(function (r) { return r.tpi; });
      } else {
        const trend = M.cityTrend(DEMO_DATE);
        const bias = detail.tpi / (trend[h].avgTpi || 1);
        labels = trend.map(function (r) { return S.hourLabel(r.hour); });
        values = trend.map(function (r) { return Math.round(r.avgTpi * bias * 100) / 100; });
      }
      C.line(document.getElementById('q-detail-chart'), {
        labels: labels,
        series: [{ name: detail.name, values: values, color: '#22d3ee' }],
        height: 180, min: 1, decimals: 2
      });
    }
    ['q-hour', 'q-district', 'q-class', 'q-key'].forEach(function (id) {
      document.getElementById(id).addEventListener('input', render);
      document.getElementById(id).addEventListener('change', render);
    });
    document.getElementById('q-reset').addEventListener('click', function () {
      document.getElementById('q-hour').value = 8;
      document.getElementById('q-district').value = '';
      document.getElementById('q-class').value = '';
      document.getElementById('q-key').value = '';
      render();
    });
    render();
  }

  /* ============================================================
     3. 拥堵分析
     ============================================================ */
  async function initCongestion() {
    const content = S.mountWorkbench('congestion', '拥堵分析', '全网时变趋势、拥堵路段排名、等级构成与超阈值告警');
    const [trend, rank, shares, alarms] = await Promise.all([
      fetchOr(function () { return A.trend().then(A.normalizeTrend); }, function () { return M.cityTrend(DEMO_DATE); }),
      fetchOr(function () { return A.rank(8, 10); }, function () {
        return M.metricsForHour(DEMO_DATE, 8).sort(function (a, b) { return b.tpi - a.tpi; }).slice(0, 10);
      }),
      fetchOr(function () { return A.levelShare(8); }, function () {
        const peak = M.metricsForHour(DEMO_DATE, 8);
        return AGG.map(function (lv) {
          return { level: lv.key, label: lv.label, cnt: peak.filter(function (r) { return r.level === lv.key; }).length, color: lv.color };
        });
      }),
      fetchOr(function () { return A.alarms(8, 1.8); }, function () { return []; })
    ]);
    const online = A.getMode() === 'api';
    const peak = M.metricsForHour(DEMO_DATE, 8);
    const levelCounts = shares.map(function (s) {
      return { label: s.label || LEVEL_LABEL[s.level], color: s.color, value: s.cnt };
    });
    const alarmRows = online ? alarms : rank.filter(function (r) { return r.tpi >= 1.8; }).map(function (r) {
      return { name: r.name, tpi: r.tpi, level: r.level, suggestion: '建议错峰出行或绕行相邻主干道' };
    });

    content.innerHTML =
      '<div class="kpi-grid">' +
      '  <div class="panel kpi-card"><div class="kpi-label">早高峰全网平均 TPI</div><div class="kpi-value">' + avg(trend.slice(7, 10), 'avgTpi').toFixed(2) + '</div><div class="kpi-foot">07:00–09:00 均值</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">晚高峰全网平均 TPI</div><div class="kpi-value">' + avg(trend.slice(17, 20), 'avgTpi').toFixed(2) + '</div><div class="kpi-foot">17:00–19:00 均值</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">08:00 拥堵及以上路段</div><div class="kpi-value" style="color:var(--level-jam)">' + rank.filter(function (r) { return r.tpi >= 1.8; }).length + '</div><div class="kpi-foot">共 18 条监测路段</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">08:00 全网平均车速</div><div class="kpi-value">' + avg(peak, 'avgSpeed').toFixed(1) + '<span class="kpi-unit">km/h</span></div><div class="kpi-foot">' + (online ? 'REST API 实测查询' : '离线合成数据') + '</div></div>' +
      '</div>' +
      '<div class="panel mt-16"><div class="panel-head"><h3 class="panel-title">24 小时拥堵指数与平均车速变化</h3><span class="panel-sub">' + DEMO_DATE + ' · 合成数据</span></div>' +
      '  <div class="panel-body"><div id="cg-trend" class="chart-box"></div>' +
      '  <div class="legend"><span class="legend-item"><span class="legend-swatch" style="background:#22d3ee"></span>平均拥堵指数 TPI</span>' +
      '  <span class="legend-item"><span class="legend-swatch" style="background:#eab308"></span>平均车速 (÷5 缩放显示)</span></div></div></div>' +
      '<div class="wb-grid-2 mt-16">' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">08:00 拥堵指数 TOP 10</h3><span class="panel-sub">按 TPI 降序</span></div><div class="panel-body"><div id="cg-rank"></div></div></div>' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">路况等级构成</h3><span class="panel-sub">08:00 路段数占比</span></div><div class="panel-body"><div id="cg-level"></div></div></div>' +
      '</div>' +
      '<div class="panel mt-16"><div class="panel-head"><h3 class="panel-title">拥堵告警记录</h3><span class="panel-sub">连续两个统计窗口超过阈值 1.80</span></div>' +
      '  <div class="table-wrap"><table class="data-table"><thead><tr><th>路段</th><th>统计窗口</th><th class="num">TPI</th><th class="num">阈值</th><th>等级</th><th>建议</th></tr></thead><tbody id="cg-alarms"></tbody></table></div></div>';

    C.line(document.getElementById('cg-trend'), {
      labels: trend.map(function (r) { return S.hourLabel(r.hour); }),
      series: [
        { name: '平均拥堵指数 TPI', values: trend.map(function (r) { return r.avgTpi; }), color: '#22d3ee' },
        { name: '平均车速(缩放)', values: trend.map(function (r) { return Math.round(r.avgSpeed / 5 * 100) / 100; }), color: '#eab308' }
      ], height: 250, min: 1, decimals: 2
    });
    C.hbar(document.getElementById('cg-rank'), {
      items: rank.slice(0, 10).map(function (r) {
        return { label: r.name, value: r.tpi, color: M.levelOf(r.tpi).color };
      }), max: 3.4, decimals: 2, unit: ' (TPI)'
    });
    C.donut(document.getElementById('cg-level'), { items: levelCounts, centerLabel: '监测路段', centerValue: levelCounts.reduce(function (s, x) { return s + x.value; }, 0) });
    document.getElementById('cg-alarms').innerHTML = alarmRows.slice(0, 8).map(function (r) {
      const lv = M.levelOf(r.tpi);
      return '<tr><td>' + esc(r.name) + '</td><td class="mono">' + DEMO_DATE + ' ' + S.hourLabel(8) + '</td>' +
        '<td class="num" style="color:' + lv.color + ';font-weight:700">' + Number(r.tpi).toFixed(2) + '</td><td class="num">' + (r.threshold || 1.80) + '</td>' +
        '<td>' + S.badge(lv) + '</td><td class="small muted">' + esc(r.suggestion || '建议错峰出行或绕行相邻主干道') + '</td></tr>';
    }).join('');
  }

  /* ============================================================
     4. OD 通勤分析
     ============================================================ */
  async function initOdAnalysis() {
    const content = S.mountWorkbench('od-analysis', 'OD 通勤分析', '按起讫交通小区分析通勤流向与跨江通道压力');
    const zones = M.zones;
    content.innerHTML =
      '<div class="panel"><div class="panel-body"><div class="filter-bar">' +
      '<label>时段</label><div class="pill-tabs" id="od-tabs">' +
      '  <button class="btn btn-sm active" data-period="am">早高峰 07–09</button>' +
      '  <button class="btn btn-sm" data-period="noon">平峰 11–14</button>' +
      '  <button class="btn btn-sm" data-period="pm">晚高峰 17–19</button>' +
      '</div><span class="data-note">OD 矩阵为合成数据，用于方法演示</span></div></div></div>' +
      '<div class="panel mt-16"><div class="panel-head"><h3 class="panel-title">起讫小区 OD 热力矩阵</h3><span class="panel-sub" id="od-note"></span></div>' +
      '  <div class="panel-body"><div id="od-heat" class="chart-box"></div></div></div>' +
      '<div class="wb-grid-2 mt-16">' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">主要通勤流向 TOP 8</h3></div><div class="panel-body"><div id="od-flow"></div></div></div>' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">跨江 / 非跨江出行构成</h3></div><div class="panel-body"><div id="od-cross"></div></div></div>' +
      '</div>';

    async function render(period) {
      const [matrix, flows] = await Promise.all([
        fetchOr(function () { return A.odMatrix(period); }, function () { return M.odMatrix(period); }),
        fetchOr(function () { return A.odFlows(period, 8); }, function () { return null; })
      ]);
      const online = A.getMode() === 'api';
      const data = zones.map(function (o) {
        return zones.map(function (d) {
          const row = matrix.find(function (x) { return (x.origin_zone || x.origin) === o && (x.dest_zone || x.dest) === d; });
          return row ? Number(row.trip_count || row.trips || 0) : 0;
        });
      });
      document.getElementById('od-note').textContent =
        (period === 'am' ? '早高峰' : period === 'pm' ? '晚高峰' : '平峰') + ' · 单位：次 · ' + (online ? 'REST API' : '离线合成');
      C.heatmap(document.getElementById('od-heat'), { rows: zones, cols: zones, data: data });

      let top, cross, inner;
      if (online && flows) {
        top = flows.top_flows;
        const share = flows.cross_river_share || [];
        cross = (share.find(function (s) { return s.category === '跨江出行'; }) || {}).trip_count || 0;
        inner = (share.find(function (s) { return s.category === '同岸出行'; }) || {}).trip_count || 0;
      } else {
        top = matrix.filter(function (x) { return x.origin !== x.dest; })
          .sort(function (a, b) { return b.trips - a.trips; }).slice(0, 8);
        cross = matrix.filter(function (x) { return x.crossRiver && x.origin !== x.dest; })
          .reduce(function (s, x) { return s + x.trips; }, 0);
        inner = matrix.filter(function (x) { return !x.crossRiver && x.origin !== x.dest; })
          .reduce(function (s, x) { return s + x.trips; }, 0);
      }
      C.hbar(document.getElementById('od-flow'), {
        items: top.map(function (x) {
          return { label: (x.origin_zone || x.origin) + ' → ' + (x.dest_zone || x.dest),
                   value: Number(x.trip_count || x.trips), color: (x.cross_river || x.crossRiver) ? '#22d3ee' : '#38bdf8' };
        }),
        max: Math.max.apply(null, top.map(function (x) { return Number(x.trip_count || x.trips); })), decimals: 0, unit: ' 次'
      });
      C.donut(document.getElementById('od-cross'), {
        items: [
          { label: '跨江出行', value: cross, color: '#22d3ee' },
          { label: '同岸出行', value: inner, color: '#2f4f7f' }
        ], centerLabel: '出行总量', centerValue: (cross + inner).toLocaleString()
      });
    }
    document.querySelectorAll('#od-tabs button').forEach(function (btn) {
      btn.addEventListener('click', function () {
        document.querySelectorAll('#od-tabs button').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        render(btn.dataset.period);
      });
    });
    render('am');
  }

  /* ============================================================
     5. 智能问答
     ============================================================ */
  function initQa() {
    const content = S.mountWorkbench('qa', '智能问答', 'RAG 检索增强 + 白名单只读查询 · 带引用溯源与越界拒答');
    content.innerHTML =
      '<div class="qa-layout">' +
      '  <div class="panel qa-chat"><div class="panel-head"><h3 class="panel-title">交通问询助手</h3>' +
      '    <span class="panel-sub">向量检索 · 引用溯源 · 输出校验 · 不编造数值</span></div>' +
      '    <div class="qa-messages" id="qa-messages"></div>' +
      '    <div class="qa-input-row"><input class="input" id="qa-input" placeholder="例如：早高峰哪条路最堵？拥堵指数怎么算？">' +
      '      <button class="btn btn-primary" id="qa-send">发送</button></div></div>' +
      '  <div class="wb-stack">' +
      '    <div class="panel"><div class="panel-head"><h3 class="panel-title">知识库状态</h3></div>' +
      '      <div class="panel-body" id="qa-kb-stat"><div class="small muted">正在读取知识库索引…</div></div></div>' +
      '    <div class="panel"><div class="panel-head"><h3 class="panel-title">推荐提问</h3></div><div class="panel-body"><div class="qa-suggest" id="qa-suggest"></div></div></div>' +
      '    <div class="panel"><div class="panel-head"><h3 class="panel-title">能力边界</h3></div><div class="panel-body small muted">' +
      '      <p style="margin:0 0 6px;text-indent:0">✓ 指标口径、清洗规则与来源说明（RAG 检索）</p>' +
      '      <p style="margin:0 0 6px;text-indent:0">✓ 指定路段/时段的只读白名单查询</p>' +
      '      <p style="margin:0 0 6px;text-indent:0">✓ 混合问题：数值查询 + 口径解释</p>' +
      '      <p style="margin:0;text-indent:0">✕ 真实个人轨迹、车牌、天气等越界问题一律拒答</p>' +
      '</div></div></div>' +
      '</div>';

    const suggestions = [
      '拥堵指数是怎么计算的？', '早高峰哪条路段最堵？', '跨江通道晚高峰拥堵情况如何，为什么？',
      '数据清洗规则有哪些？', '数据来源是真实的吗？', '某辆车的车牌今天去过哪里？'
    ];
    document.getElementById('qa-suggest').innerHTML = suggestions.map(function (s) {
      return '<button class="btn btn-sm" data-q="' + esc(s) + '">' + esc(s) + '</button>';
    }).join('');

    // 读取知识库索引元信息（文档数、切片数、向量模型、评测集题数）
    A.qaKb().then(function (kb) {
      const m = kb.meta || {};
      document.getElementById('qa-kb-stat').innerHTML =
        '<div class="qa-kb-stat"><span>知识文档</span><strong>' + esc(m.doc_count || kb.documents.length) + ' 份</strong></div>' +
        '<div class="qa-kb-stat"><span>向量切片</span><strong>' + esc(m.chunk_count || kb.embedding_count) + ' 片</strong></div>' +
        '<div class="qa-kb-stat"><span>向量模型</span><strong>' + esc(m.model_name || '-') + '</strong></div>' +
        '<div class="qa-kb-stat"><span>拒答阈值</span><strong>' + esc(m.min_score || '-') + '</strong></div>' +
        '<div class="qa-kb-stat"><span>评测集</span><strong>' + esc(kb.eval_case_count || 0) + ' 题</strong></div>';
    }).catch(function () {
      document.getElementById('qa-kb-stat').innerHTML = '<div class="small muted">离线演示模式：知识库状态不可用</div>';
    });

    const box = document.getElementById('qa-messages');
    function appendMsg(role, html) {
      const div = document.createElement('div');
      div.className = 'qa-msg ' + role;
      div.innerHTML = '<div class="qa-avatar">' + (role === 'user' ? '我' : 'AI') + '</div><div class="qa-bubble">' + html + '</div>';
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
      return div;
    }
    const INTENT_LABEL = { doc: '文档 RAG', data: '只读查询', hybrid: '混合问答', refuse: '安全拒答', unknown: '知识检索' };
    async function ask(text) {
      if (!text.trim()) return;
      appendMsg('user', esc(text));
      let res;
      try {
        res = await A.ask(text);
        setApiStatus(true);
      } catch (e) {
        res = M.answerQuestion(text);
        res.question_id = null;
        setApiStatus(false);
      }
      let html = esc(res.answer).replace(/\n/g, '<br>');
      const cites = Array.isArray(res.citations) ? res.citations : [];
      if (cites.length) {
        html += '<div class="qa-cite">引用依据：' + cites.map(function (c) { return '<span>' + esc(c) + '</span>'; }).join('') + '</div>';
      }
      const chunks = Array.isArray(res.retrieved_chunks) ? res.retrieved_chunks : [];
      if (chunks.length) {
        html += '<details class="qa-evidence"><summary>RAG 检索依据（' + chunks.length + ' 个切片）</summary><ul>' +
          chunks.map(function (c) {
            return '<li>[' + (c.ref || '-') + '] ' + esc(c.title) + ' · ' + esc(c.section) + '（得分 ' + esc(c.score) + '）</li>';
          }).join('') + '</ul></details>';
      }
      if (res.generated_sql) {
        html += '<details class="qa-evidence"><summary>白名单参数化查询（只读）</summary><div class="qa-sql">' +
          esc(res.generated_sql) + '</div></details>';
      }
      html += '<div class="qa-meta-row"><span>' + esc(res.data_time || res.dataTime || '') +
        ' · ' + esc(INTENT_LABEL[res.intent] || res.intent) + '</span>' +
        '<span>' + (res.refused ? '拒答/无命中' : '校验 ' + esc(res.output_check || 'PASS')) +
        ' · <a href="#" class="qa-fb" data-ok="1">有帮助</a> / <a href="#" class="qa-fb" data-ok="0">需改进</a></span></div>';
      const msg = appendMsg('assistant', html);
      msg.querySelectorAll('.qa-fb').forEach(function (a) {
        a.addEventListener('click', async function (e) {
          e.preventDefault();
          const rating = a.dataset.ok === '1' ? 'up' : 'down';
          if (res.question_id) {
            try { await A.feedback(res.question_id, rating); } catch (err) { /* 离线忽略 */ }
          }
          a.parentNode.textContent = res.question_id ? '已记录反馈至 qa_log' : '离线模式：反馈未记录';
        });
      });
    }
    appendMsg('assistant', '你好！我是南昌城市交通网系统的问询助手。知识类问题通过 RAG 检索项目口径文档并附引用，数值类问题通过只读白名单模板查询 SQLite，越界或无依据问题将明确拒答。');
    document.getElementById('qa-send').addEventListener('click', function () {
      const inp = document.getElementById('qa-input');
      ask(inp.value); inp.value = '';
    });
    document.getElementById('qa-input').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { ask(e.target.value); e.target.value = ''; }
    });
    document.querySelectorAll('#qa-suggest button').forEach(function (b) {
      b.addEventListener('click', function () { ask(b.dataset.q); });
    });
  }

  /* ============================================================
     6. 数据质量
     ============================================================ */
  async function initQuality() {
    const content = S.mountWorkbench('data-quality', '数据质量', '清洗规则命中、批次对账与脱敏检查（REST API 实时查询）');
    const q = await fetchOr(function () { return A.quality(); }, function () { return null; });
    const summary = q ? q.summary : null;
    const rules = q ? q.rules : M.qualityRules.map(function (r) {
      return { rule_code: r.code, table_name: 'ods_trajectory', input_rows: r.input, hit_rows: r.hit, action: r.action };
    });
    const audits = q ? q.audits : [];
    const sources = q ? q.sources : [];
    const totalInput = rules.reduce(function (s, r) { return s + Number(r.input_rows || 0); }, 0);
    const totalHit = rules.reduce(function (s, r) { return s + Number(r.hit_rows || 0); }, 0);
    const privacyHit = rules.find(function (r) { return r.rule_code === 'CL-08'; });
    const inRows = summary ? summary.input_rows : 1284300;
    const outRows = summary ? summary.output_rows : 1278251;
    const rejRows = summary ? summary.rejected_rows : 5421;
    const isoRows = summary ? summary.isolated_rows : 628;

    content.innerHTML =
      '<div class="kpi-grid">' +
      '  <div class="panel kpi-card"><div class="kpi-label">批次编号</div><div class="kpi-value" style="font-size:20px">' + esc(summary ? summary.batch_id : 'B20261014-01') + '</div><div class="kpi-foot">' + (q ? 'REST API 实时查询' : '离线演示数据') + '</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">规则扫描总量</div><div class="kpi-value">' + totalInput.toLocaleString() + '</div><div class="kpi-foot">按规则累计扫描行数</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">规则命中总数</div><div class="kpi-value" style="color:var(--level-jam)">' + totalHit.toLocaleString() + '</div><div class="kpi-foot">剔除 + 隔离 + 标注</div></div>' +
      '  <div class="panel kpi-card"><div class="kpi-label">敏感字段原文检出</div><div class="kpi-value" style="color:var(--level-smooth)">' + (privacyHit ? privacyHit.hit_rows : 0) + '</div><div class="kpi-foot">CL-08 脱敏校验通过</div></div>' +
      '</div>' +
      '<div class="panel mt-16"><div class="panel-head"><h3 class="panel-title">清洗规则命中明细</h3><span class="panel-sub">对应需求文档 CL-01 ~ CL-08</span></div>' +
      '  <div class="table-wrap"><table class="data-table"><thead><tr><th>规则编号</th><th>数据表</th><th class="num">扫描行数</th><th class="num">命中行数</th><th class="num">剔除</th><th class="num">隔离</th></tr></thead><tbody>' +
      rules.map(function (r) {
        return '<tr><td class="mono">' + esc(r.rule_code) + '</td><td class="mono small">' + esc(r.table_name || '') + '</td>' +
          '<td class="num">' + Number(r.input_rows || 0).toLocaleString() + '</td>' +
          '<td class="num">' + Number(r.hit_rows || 0).toLocaleString() + '</td>' +
          '<td class="num">' + Number(r.rejected_rows || 0).toLocaleString() + '</td>' +
          '<td class="num">' + Number(r.isolated_rows || 0).toLocaleString() + '</td></tr>';
      }).join('') + '</tbody></table></div></div>' +
      '<div class="wb-grid-2 mt-16">' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">批次对账等式</h3></div><div class="panel-body small">' +
      '    <p style="text-indent:0">输入 <span class="mono">' + inRows.toLocaleString() + '</span> − 剔除 <span class="mono">' + rejRows.toLocaleString() +
      '</span> − 隔离 <span class="mono">' + isoRows.toLocaleString() + '</span> = 输出 <span class="mono">' + outRows.toLocaleString() + '</span></p>' +
      '    <p style="text-indent:0"><span class="badge badge-smooth">' + (summary && summary.reconcile_ok ? '校验通过' : '演示对账') + '</span> 脚本自动校验，重复运行同一批次结果一致（幂等）。</p>' +
      '  </div></div>' +
      '  <div class="panel"><div class="panel-head"><h3 class="panel-title">任务运行日志</h3></div><div class="panel-body small muted">' +
      (audits.length ? audits.map(function (a) {
        return '<div class="mono" style="line-height:1.9">[' + esc(a.started_at) + '] ' + esc(a.stage) + ' · ' + esc(a.status) +
          ' · ' + (a.rows_out == null ? '-' : a.rows_out + ' 行') + '</div>';
      }).join('') : '<div class="mono" style="line-height:1.9">离线模式：请启动 REST API 查看实时审计日志</div>') +
      (sources.length ? '<div class="small" style="margin-top:10px">官方公开来源：' + sources.map(function (s) { return esc(s.source_name); }).join('、') + '</div>' : '') +
      '  </div></div>' +
      '</div>';
  }

  const PAGES = {
    dashboard: initDashboard,
    'road-query': initRoadQuery,
    congestion: initCongestion,
    'od-analysis': initOdAnalysis,
    qa: initQa,
    'data-quality': initQuality
  };

  document.addEventListener('DOMContentLoaded', function () {
    const page = document.body.dataset.page;
    if (PAGES[page]) PAGES[page]();
  });
})(window);
