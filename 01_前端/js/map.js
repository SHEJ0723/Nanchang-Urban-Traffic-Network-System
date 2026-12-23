/* ============================================================
   map.js —— 腾讯地图 GL JS 合规封装（代理模式，前端零密钥）
   使用前提：页面 head 在加载 SDK 前已配置 window._TMapSecurityConfig
   底图不可用（离线/未替换 WorkBuddy 运行占位符）时自动降级为提示层，
   其余指标、排名与图表不受影响。
   ============================================================ */
(function (global) {
  'use strict';

  const CENTER = { lat: 28.682, lng: 115.872 };
  let mapInstance = null;
  let lineLayer = null;

  function showFallback(container, reason) {
    const box = typeof container === 'string' ? document.querySelector(container) : container;
    if (!box) return;
    let fb = box.querySelector('.map-fallback');
    if (!fb) {
      fb = document.createElement('div');
      fb.className = 'map-fallback';
      box.appendChild(fb);
    }
    fb.innerHTML =
      '<strong>底图暂未加载</strong>' +
      '<div>' + (reason || '请在 WorkBuddy 预览环境打开，或按合规要求配置地图服务后刷新。') + '</div>' +
      '<div class="small">地图底图使用腾讯地图（代理模式，前端不暴露密钥）；路段指标与图表仍可正常使用。</div>';
  }

  function hideFallback(container) {
    const box = typeof container === 'string' ? document.querySelector(container) : container;
    if (!box) return;
    const fb = box.querySelector('.map-fallback');
    if (fb) fb.remove();
  }

  /**
   * 初始化地图并叠加路段拥堵着色
   * @param {string|HTMLElement} container 容器
   * @param {Array} metrics 路段指标数组（含 coords、levelColor、name 等）
   * @param {Function} onSelect 点击路段回调
   */
  function render(container, metrics, onSelect) {
    const box = typeof container === 'string' ? document.querySelector(container) : container;
    if (!box) return;
    if (!global.TMap || !global.TMap.Map) {
      showFallback(box, '地图 SDK 未加载（离线环境或运行占位符未替换）。');
      return;
    }
    try {
      if (!mapInstance) {
        mapInstance = new global.TMap.Map(box, {
          zoom: 12,
          center: new global.TMap.LatLng(CENTER.lat, CENTER.lng)
        });
      }
      hideFallback(box);
      if (lineLayer) lineLayer.setMap(null);

      const colorMap = {
        smooth: '#22c55e', slow: '#eab308', jam: '#f97316', heavy: '#ef4444'
      };
      const styles = {};
      Object.keys(colorMap).forEach(function (key) {
        styles[key] = new global.TMap.PolylineStyle({
          color: colorMap[key], width: 7, borderWidth: 1, borderColor: '#061426', lineCap: 'round'
        });
      });

      const geometries = metrics.map(function (m) {
        return {
          id: m.id,
          styleId: m.level,
          paths: m.coords.map(function (p) { return new global.TMap.LatLng(p[0], p[1]); })
        };
      });

      lineLayer = new global.TMap.MultiPolyline({ map: mapInstance, styles: styles, geometries: geometries });
      if (typeof onSelect === 'function') {
        lineLayer.on('click', function (evt) {
          const id = evt && evt.geometry && evt.geometry.id;
          const hit = metrics.find(function (m) { return m.id === id; });
          if (hit) onSelect(hit);
        });
      }
    } catch (err) {
      showFallback(box, '地图初始化失败：' + (err && err.message ? err.message : '未知错误'));
    }
  }

  function focusSegment(seg) {
    if (!mapInstance || !seg || !seg.coords || !seg.coords.length || !global.TMap) return;
    const p = seg.coords[Math.floor(seg.coords.length / 2)];
    try {
      mapInstance.easeTo({ center: new global.TMap.LatLng(p[0], p[1]), zoom: 13 }, { duration: 400 });
    } catch (e) { /* 忽略动画异常 */ }
  }

  global.TrafficMap = { render: render, focusSegment: focusSegment, showFallback: showFallback };
})(window);
