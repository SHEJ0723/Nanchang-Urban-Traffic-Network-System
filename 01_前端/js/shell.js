/* ============================================================
   shell.js —— 工作台侧边栏 / 顶栏注入与通用工具
   所有子页面共用，保证导航结构与跳转一致
   ============================================================ */
(function (global) {
  'use strict';

  const NAV = [
    { group: '态势查询', items: [
      { href: 'road-query.html', icon: '◈', label: '路段查询' },
      { href: 'congestion.html', icon: '▤', label: '拥堵分析' }
    ]},
    { group: '专题分析', items: [
      { href: 'od-analysis.html', icon: '⇄', label: 'OD 通勤分析' },
      { href: 'qa.html', icon: '✦', label: '智能问答' }
    ]},
    { group: '运维与质量', items: [
      { href: 'data-quality.html', icon: '✓', label: '数据质量' }
    ]}
  ];

  function basePrefix() {
    return location.pathname.replace(/\\/g, '/').indexOf('/pages/') !== -1 ? '../' : './';
  }

  function buildSidebar(activeKey) {
    const base = basePrefix();
    let html = '<aside class="wb-sidebar">' +
      '<div class="wb-brand"><div class="title">南昌城市交通网</div><div class="sub">分析工作台 · 科技蓝青</div></div>' +
      '<nav class="wb-nav">';
    NAV.forEach(function (g) {
      html += '<div class="wb-nav-group">' + g.group + '</div>';
      g.items.forEach(function (it) {
        const key = it.href.replace('.html', '');
        html += '<a href="' + base + it.href + '" class="' + (key === activeKey ? 'active' : '') + '">' +
                '<span class="icon">' + it.icon + '</span><span>' + it.label + '</span></a>';
      });
    });
    html += '</nav><div class="wb-sidebar-foot">合成演示数据 · SYNTH-V1<br>离线可运行原型</div></aside>';
    return html;
  }

  function mountWorkbench(activeKey, title, subtitle) {
    const base = basePrefix();
    const host = document.getElementById('app-shell');
    if (host) {
      host.className = 'wb-layout';
      host.innerHTML = buildSidebar(activeKey) +
        '<div class="wb-main">' +
        '  <header class="wb-topbar">' +
        '    <div><h2>' + title + '</h2><div class="small muted">' + (subtitle || '') + '</div></div>' +
        '    <div class="wb-topbar-right">' +
        '      <span class="badge badge-info" id="api-status">连接中…</span>' +
        '      <a class="btn btn-sm" href="' + base + 'index.html">返回态势大屏</a>' +
        '    </div>' +
        '  </header>' +
        '  <main class="wb-content" id="page-content"></main>' +
        '</div>';
    }
    // 工作台首页/问答页不触发业务查询，主动探测一次 API 以初始化连接状态徽标
    if (global.ApiClient && typeof global.ApiClient.health === 'function') {
      global.ApiClient.health().then(function () {
        const el = document.getElementById('api-status');
        if (el) { el.className = 'badge badge-smooth'; el.textContent = '● 已连接 REST API'; }
      }).catch(function () {
        const el = document.getElementById('api-status');
        if (el) { el.className = 'badge badge-slow'; el.textContent = '● 离线演示（合成数据）'; }
      });
    }
    return document.getElementById('page-content');
  }

  function startClock(el) {
    if (!el) return;
    function tick() {
      const d = new Date();
      const p = function (n) { return n < 10 ? '0' + n : '' + n; };
      el.textContent = d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
        ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
    }
    tick();
    setInterval(tick, 1000);
  }

  function hourLabel(h) { return (h < 10 ? '0' : '') + h + ':00'; }
  function badge(levelInfo) {
    return '<span class="badge ' + levelInfo.badge + '"><span class="dot dot-' + levelInfo.key + '"></span>' + levelInfo.label + '</span>';
  }

  global.Shell = {
    mountWorkbench: mountWorkbench,
    basePrefix: basePrefix,
    startClock: startClock,
    hourLabel: hourLabel,
    badge: badge
  };
})(window);
