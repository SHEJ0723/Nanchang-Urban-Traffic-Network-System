/* ============================================================
   charts.js —— 零依赖原生 SVG 图表
   不引用任何 CDN，保证实验室离线环境可完整演示
   ============================================================ */
(function (global) {
  'use strict';

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // 折线图（支持多系列 + 面积填充）
  function line(el, cfg) {
    const W = 680, H = cfg.height || 240;
    const pad = { l: 44, r: 16, t: 18, b: 30 };
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const labels = cfg.labels || [];
    const series = cfg.series || [];
    let max = 0, min = 0;
    series.forEach(function (s) {
      s.values.forEach(function (v) { if (v > max) max = v; if (v < min) min = v; });
    });
    if (cfg.min !== undefined) min = cfg.min;
    if (cfg.max !== undefined) max = cfg.max;
    const span = Math.max(1e-6, max - min);
    max = max + span * 0.1;
    const yScale = function (v) { return pad.t + ih - (v - min) / (max - min) * ih; };
    const xScale = function (i) { return pad.l + (labels.length < 2 ? 0 : i / (labels.length - 1) * iw); };

    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(cfg.title || '折线图') + '">';
    svg += '<defs><linearGradient id="areaGrad" x1="0" x2="0" y1="0" y2="1">' +
           '<stop offset="0%" stop-color="' + (series[0] ? series[0].color : '#22d3ee') + '" stop-opacity="0.28"/>' +
           '<stop offset="100%" stop-color="' + (series[0] ? series[0].color : '#22d3ee') + '" stop-opacity="0"/>' +
           '</linearGradient></defs>';
    // 网格与 Y 轴刻度
    for (let g = 0; g <= 4; g++) {
      const y = pad.t + g * ih / 4;
      const val = max - g * (max - min) / 4;
      svg += '<line x1="' + pad.l + '" y1="' + y + '" x2="' + (W - pad.r) + '" y2="' + y +
             '" stroke="var(--chart-grid)" stroke-dasharray="3 3"/>';
      svg += '<text x="' + (pad.l - 8) + '" y="' + (y + 4) + '" text-anchor="end" font-size="10" fill="var(--chart-axis)">' +
             val.toFixed(cfg.decimals || 1) + '</text>';
    }
    // X 轴标签
    const step = Math.max(1, Math.ceil(labels.length / 12));
    labels.forEach(function (lb, i) {
      if (i % step === 0 || i === labels.length - 1) {
        svg += '<text x="' + xScale(i) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" fill="var(--chart-axis)">' +
               esc(lb) + '</text>';
      }
    });
    // 面积与折线
    series.forEach(function (s, si) {
      const pts = s.values.map(function (v, i) { return xScale(i) + ',' + yScale(v); });
      if (si === 0 && cfg.area !== false && pts.length > 1) {
        svg += '<polygon points="' + pad.l + ',' + (pad.t + ih) + ' ' + pts.join(' ') + ' ' + (xScale(pts.length - 1)) + ',' + (pad.t + ih) +
               '" fill="url(#areaGrad)"/>';
      }
      svg += '<polyline fill="none" stroke="' + s.color + '" stroke-width="2.2" stroke-linejoin="round" points="' + pts.join(' ') + '"/>';
      if (cfg.dots !== false) {
        s.values.forEach(function (v, i) {
          svg += '<circle cx="' + xScale(i) + '" cy="' + yScale(v) + '" r="2.8" fill="' + s.color + '"><title>' +
                 esc(labels[i]) + ' · ' + esc(s.name) + ': ' + v + (cfg.unit || '') + '</title></circle>';
        });
      }
    });
    svg += '</svg>';
    el.innerHTML = svg;
  }

  // 横向条形排名图
  function hbar(el, cfg) {
    const items = cfg.items || [];
    const rowH = 28, padTop = 6, labelW = 150, rightW = 56;
    const W = 680, H = padTop + items.length * rowH + 8;
    const max = cfg.max || Math.max.apply(null, items.map(function (d) { return d.value; }).concat([1]));
    const barW = W - labelW - rightW;
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(cfg.title || '排名条形图') + '">';
    items.forEach(function (d, i) {
      const y = padTop + i * rowH;
      const w = Math.max(2, d.value / max * barW);
      svg += '<text x="' + (labelW - 10) + '" y="' + (y + 17) + '" text-anchor="end" font-size="11" fill="var(--text)">' +
             esc(d.label.length > 13 ? d.label.slice(0, 12) + '…' : d.label) + '</text>';
      svg += '<rect x="' + labelW + '" y="' + (y + 5) + '" width="' + barW + '" height="14" rx="3" fill="var(--chart-grid)"/>';
      svg += '<rect x="' + labelW + '" y="' + (y + 5) + '" width="' + w + '" height="14" rx="3" fill="' + d.color + '"><title>' +
             esc(d.label) + ': ' + d.value + (cfg.unit || '') + '</title></rect>';
      svg += '<text x="' + (W - 4) + '" y="' + (y + 17) + '" text-anchor="end" font-size="11" font-weight="700" fill="' + d.color + '">' +
             d.value.toFixed(cfg.decimals || 2) + '</text>';
    });
    svg += '</svg>';
    el.innerHTML = svg;
  }

  // 环形占比图
  function donut(el, cfg) {
    const items = cfg.items || [];
    const total = items.reduce(function (s, d) { return s + d.value; }, 0) || 1;
    const W = 320, H = 200, cx = 100, cy = 100, r = 68, sw = 22;
    let angle = -Math.PI / 2;
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(cfg.title || '占比环形图') + '">';
    svg += '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="var(--chart-grid)" stroke-width="' + sw + '"/>';
    items.forEach(function (d) {
      const frac = d.value / total;
      const end = angle + frac * Math.PI * 2;
      const x1 = cx + r * Math.cos(angle), y1 = cy + r * Math.sin(angle);
      const x2 = cx + r * Math.cos(end), y2 = cy + r * Math.sin(end);
      const large = frac > 0.5 ? 1 : 0;
      svg += '<path d="M ' + x1 + ' ' + y1 + ' A ' + r + ' ' + r + ' 0 ' + large + ' 1 ' + x2 + ' ' + y2 +
             '" fill="none" stroke="' + d.color + '" stroke-width="' + sw + '"><title>' +
             esc(d.label) + ': ' + d.value + ' (' + (frac * 100).toFixed(1) + '%)</title></path>';
      angle = end;
    });
    svg += '<text x="' + cx + '" y="' + (cy - 2) + '" text-anchor="middle" font-size="22" font-weight="700" fill="var(--text)">' +
           esc(cfg.centerValue !== undefined ? cfg.centerValue : total) + '</text>';
    svg += '<text x="' + cx + '" y="' + (cy + 18) + '" text-anchor="middle" font-size="11" fill="var(--text-muted)">' +
           esc(cfg.centerLabel || '总计') + '</text>';
    // 右侧图例
    items.forEach(function (d, i) {
      const y = 52 + i * 26;
      svg += '<rect x="192" y="' + (y - 9) + '" width="10" height="10" rx="2" fill="' + d.color + '"/>';
      svg += '<text x="208" y="' + y + '" font-size="11" fill="var(--text)">' + esc(d.label) + '</text>';
      svg += '<text x="312" y="' + y + '" text-anchor="end" font-size="11" fill="var(--text-muted)">' +
             (d.value / total * 100).toFixed(1) + '%</text>';
    });
    svg += '</svg>';
    el.innerHTML = svg;
  }

  // 热力矩阵（OD 起讫小区 × 出行量）
  function heatmap(el, cfg) {
    const rows = cfg.rows || [], cols = cfg.cols || [], data = cfg.data || [];
    const cell = 42, head = 44, left = 68;
    const W = left + cols.length * cell + 10, H = head + rows.length * cell + 10;
    let max = 0;
    data.forEach(function (r) { r.forEach(function (v) { if (v > max) max = v; }); });
    max = max || 1;
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(cfg.title || '热力矩阵') + '">';
    cols.forEach(function (c, j) {
      svg += '<text x="' + (left + j * cell + cell / 2) + '" y="' + (head - 10) + '" text-anchor="middle" font-size="10" fill="var(--text-muted)">' +
             esc(c) + '</text>';
    });
    rows.forEach(function (r, i) {
      svg += '<text x="' + (left - 8) + '" y="' + (head + i * cell + cell / 2 + 4) + '" text-anchor="end" font-size="10" fill="var(--text-muted)">' +
             esc(r) + '</text>';
      cols.forEach(function (c, j) {
        const v = data[i][j] || 0;
        const t = v / max;
        const fill = v === 0 ? 'var(--chart-grid)' : 'rgba(34, 211, 238, ' + (0.12 + t * 0.78).toFixed(2) + ')';
        svg += '<rect x="' + (left + j * cell + 1) + '" y="' + (head + i * cell + 1) + '" width="' + (cell - 2) + '" height="' + (cell - 2) +
               '" rx="3" fill="' + fill + '"><title>' + esc(r) + ' → ' + esc(c) + ': ' + v + ' 次</title></rect>';
        if (v > 0) {
          svg += '<text x="' + (left + j * cell + cell / 2) + '" y="' + (head + i * cell + cell / 2 + 4) +
                 '" text-anchor="middle" font-size="9" fill="' + (t > 0.55 ? '#031726' : 'var(--text)') + '">' + v + '</text>';
        }
      });
    });
    svg += '</svg>';
    el.innerHTML = svg;
  }

  global.Charts = { line: line, hbar: hbar, donut: donut, heatmap: heatmap };
})(window);
