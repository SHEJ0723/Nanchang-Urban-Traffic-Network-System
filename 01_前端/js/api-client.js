/* ============================================================
   api-client.js —— 前端接入真实 REST API 的轻量客户端
   1. 统一解包 {code,message,data,meta}；
   2. 超时 2.5s，服务未启动时自动降级到 mock-data.js（离线演示）；
   3. 提供 mode 标记供页面展示「已连接 API / 离线演示」。
   ============================================================ */
(function (global) {
  'use strict';

  const API_BASE = (location.protocol === 'http:' && location.port === '8000')
    ? location.origin
    : 'http://127.0.0.1:8000';
  const TIMEOUT_MS = 2500;
  let mode = 'api';

  async function request(path, options) {
    const ctrl = new AbortController();
    const timer = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
    try {
      const res = await fetch(API_BASE + path, Object.assign({
        signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json' }
      }, options || {}));
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const json = await res.json();
      if (json.code !== 0) throw new Error(json.message || 'API error');
      mode = 'api';
      return json.data;
    } catch (err) {
      mode = 'offline';
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  // 各业务接口封装
  const get = function (path) { return request(path); };
  const API = {
    API_BASE: API_BASE,
    getMode: function () { return mode; },
    health: function () { return get('/api/health'); },
    segments: function (params) { return get('/api/segments' + (params || '')); },
    map: function (hour) { return get('/api/traffic/map?hour=' + hour); },
    hourly: function (params) { return get('/api/traffic/hourly' + (params || '')); },
    trend: function () { return get('/api/traffic/trend'); },
    rank: function (hour, topN) { return get('/api/congestion/rank?hour=' + hour + '&top_n=' + (topN || 10)); },
    levelShare: function (hour) { return get('/api/congestion/level-share?hour=' + hour); },
    alarms: function (hour, threshold) {
      return get('/api/congestion/alarms?hour=' + hour + '&threshold=' + (threshold || 1.8));
    },
    transitRoutes: function (params) { return get('/api/transit/routes' + (params || '')); },
    transitStations: function (kind) { return get('/api/transit/stations?kind=' + kind); },
    odMatrix: function (period) { return get('/api/od/matrix?period=' + period); },
    odFlows: function (period, topN) { return get('/api/od/flows?period=' + period + '&top_n=' + (topN || 8)); },
    quality: function () { return get('/api/quality/summary'); },
    ask: function (question) {
      return request('/api/qa/ask', {
        method: 'POST',
        body: JSON.stringify({ question: question })
      });
    },
    feedback: function (questionId, rating) {
      return request('/api/qa/feedback', {
        method: 'POST',
        body: JSON.stringify({ question_id: questionId, rating: rating })
      });
    },
    qaLogs: function (limit) { return get('/api/qa/logs?limit=' + (limit || 20)); },
    qaKb: function () { return get('/api/qa/kb'); }
  };

  // 内置拥堵等级判定，避免 normalizeMap 依赖 mock-data.js
  function levelOf(tpi) {
    if (tpi < 1.3) return { key: 'smooth', label: '畅通', color: '#22c55e', badge: 'badge-smooth' };
    if (tpi < 1.8) return { key: 'slow', label: '缓行', color: '#eab308', badge: 'badge-slow' };
    if (tpi < 2.5) return { key: 'jam', label: '拥堵', color: '#f97316', badge: 'badge-jam' };
    return { key: 'heavy', label: '严重拥堵', color: '#ef4444', badge: 'badge-heavy' };
  }

  // 统一字段映射：API 蛇形字段 -> 前端既有驼峰字段，保证页面渲染逻辑不变
  API.normalizeMap = function (rows) {
    return rows.map(function (r) {
      const lv = r.level === 'insufficient'
        ? { key: 'insufficient', label: '数据不足', color: '#94a3b8', badge: 'badge-info' }
        : levelOf(r.tpi);
      return Object.assign({}, r, {
        id: r.segment_id || r.id,
        roadClass: r.road_class, lengthKm: r.length_km, speedLimit: r.speed_limit,
        freeSpeed: r.free_speed, avgSpeed: r.avg_speed, travelTimeS: r.travel_time_s,
        sampleCount: r.sample_count, level: lv.key, levelLabel: lv.label,
        levelColor: lv.color, levelBadge: lv.badge,
        direction: r.tidal === 'west' ? (r.stat_hour < 13 ? '红谷滩→老城' : '老城→红谷滩') : '双向'
      });
    });
  };

  API.normalizeTrend = function (rows) {
    return rows.map(function (r) {
      return { hour: r.stat_hour, avgTpi: r.avg_tpi, avgSpeed: r.avg_speed, jamCount: r.jam_count };
    });
  };

  global.ApiClient = API;
})(window);
