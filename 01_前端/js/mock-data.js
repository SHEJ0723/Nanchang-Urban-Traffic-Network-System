/* ============================================================
   mock-data.js —— 前端演示用合成交通数据
   说明：
   1. 全部为合成数据，不对应真实南昌市交通运行实测值；
   2. 坐标为 GCJ-02 示意坐标，仅用于前端演示，非测绘成果；
   3. 使用固定伪随机种子，保证每次刷新结果一致（可复现）。
   ============================================================ */
(function (global) {
  'use strict';

  // 固定种子线性同余伪随机，保证不同页面与刷新的数据一致
  let seed = 20261012;
  function rand() {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  }

  // 拥堵等级判定口径（与需求文档第 3 章一致）
  function levelOf(tpi) {
    if (tpi < 1.3) return { key: 'smooth', label: '畅通', color: '#22c55e', badge: 'badge-smooth' };
    if (tpi < 1.8) return { key: 'slow', label: '缓行', color: '#eab308', badge: 'badge-slow' };
    if (tpi < 2.5) return { key: 'jam', label: '拥堵', color: '#f97316', badge: 'badge-jam' };
    return { key: 'heavy', label: '严重拥堵', color: '#ef4444', badge: 'badge-heavy' };
  }

  // 路段基础字典：名称、所属区、等级、长度、限速、自由流速度、潮汐特征、示意折线
  const BASE_SEGMENTS = [
    { id: 'NC-001', name: '八一大桥（跨江通道）', district: '东湖区/红谷滩区', roadClass: '快速路', lengthKm: 2.4, speedLimit: 60, freeSpeed: 55, tidal: 'west', coords: [[28.686, 115.872], [28.690, 115.876], [28.694, 115.881]] },
    { id: 'NC-002', name: '赣江大桥（跨江通道）', district: '青山湖区/红谷滩区', roadClass: '主干道', lengthKm: 2.1, speedLimit: 50, freeSpeed: 45, tidal: 'west', coords: [[28.704, 115.874], [28.707, 115.879], [28.711, 115.884]] },
    { id: 'NC-003', name: '朝阳大桥（跨江通道）', district: '西湖区/红谷滩区', roadClass: '快速路', lengthKm: 2.8, speedLimit: 60, freeSpeed: 55, tidal: 'east', coords: [[28.638, 115.858], [28.642, 115.864], [28.646, 115.871]] },
    { id: 'NC-004', name: '八一大道', district: '东湖区/西湖区', roadClass: '主干道', lengthKm: 3.6, speedLimit: 50, freeSpeed: 42, tidal: 'none', coords: [[28.672, 115.884], [28.683, 115.886], [28.695, 115.888]] },
    { id: 'NC-005', name: '阳明路', district: '东湖区', roadClass: '主干道', lengthKm: 2.9, speedLimit: 50, freeSpeed: 42, tidal: 'west', coords: [[28.694, 115.879], [28.695, 115.890], [28.696, 115.901]] },
    { id: 'NC-006', name: '北京路', district: '东湖区/青山湖区', roadClass: '主干道', lengthKm: 4.5, speedLimit: 50, freeSpeed: 44, tidal: 'none', coords: [[28.686, 115.878], [28.688, 115.896], [28.689, 115.914]] },
    { id: 'NC-007', name: '洪都大道', district: '青山湖区', roadClass: '快速路', lengthKm: 5.2, speedLimit: 60, freeSpeed: 52, tidal: 'none', coords: [[28.672, 115.906], [28.686, 115.907], [28.702, 115.909]] },
    { id: 'NC-008', name: '红谷中大道', district: '红谷滩区', roadClass: '主干道', lengthKm: 3.8, speedLimit: 50, freeSpeed: 45, tidal: 'west', coords: [[28.686, 115.844], [28.698, 115.848], [28.712, 115.851]] },
    { id: 'NC-009', name: '前湖大道', district: '红谷滩区', roadClass: '快速路', lengthKm: 4.2, speedLimit: 60, freeSpeed: 54, tidal: 'west', coords: [[28.664, 115.812], [28.670, 115.830], [28.676, 115.846]] },
    { id: 'NC-010', name: '祥云大道', district: '红谷滩区/新建区', roadClass: '快速路', lengthKm: 5.6, speedLimit: 60, freeSpeed: 55, tidal: 'west', coords: [[28.652, 115.802], [28.656, 115.826], [28.660, 115.850]] },
    { id: 'NC-011', name: '解放路', district: '西湖区/青云谱区', roadClass: '主干道', lengthKm: 4.8, speedLimit: 50, freeSpeed: 42, tidal: 'none', coords: [[28.664, 115.876], [28.666, 115.896], [28.668, 115.916]] },
    { id: 'NC-012', name: '井冈山大道', district: '青云谱区', roadClass: '主干道', lengthKm: 4.1, speedLimit: 50, freeSpeed: 40, tidal: 'none', coords: [[28.650, 115.888], [28.664, 115.889], [28.678, 115.890]] },
    { id: 'NC-013', name: '昌南大道', district: '青云谱区/南昌县', roadClass: '快速路', lengthKm: 6.3, speedLimit: 60, freeSpeed: 54, tidal: 'east', coords: [[28.626, 115.872], [28.630, 115.900], [28.633, 115.928]] },
    { id: 'NC-014', name: '迎宾大道', district: '青云谱区/南昌县', roadClass: '主干道', lengthKm: 3.9, speedLimit: 50, freeSpeed: 43, tidal: 'east', coords: [[28.609, 115.894], [28.620, 115.903], [28.631, 115.912]] },
    { id: 'NC-015', name: '抚河南路', district: '西湖区/青云谱区', roadClass: '主干道', lengthKm: 3.3, speedLimit: 50, freeSpeed: 41, tidal: 'none', coords: [[28.646, 115.898], [28.657, 115.899], [28.669, 115.900]] },
    { id: 'NC-016', name: '象湖隧道', district: '西湖区/青云谱区', roadClass: '快速路', lengthKm: 2.5, speedLimit: 60, freeSpeed: 52, tidal: 'none', coords: [[28.635, 115.878], [28.638, 115.888], [28.641, 115.898]] },
    { id: 'NC-017', name: '青山南路', district: '东湖区/青山湖区', roadClass: '主干道', lengthKm: 3.1, speedLimit: 50, freeSpeed: 43, tidal: 'none', coords: [[28.703, 115.893], [28.712, 115.896], [28.721, 115.899]] },
    { id: 'NC-018', name: '学府大道东', district: '红谷滩区', roadClass: '主干道', lengthKm: 3.4, speedLimit: 50, freeSpeed: 44, tidal: 'west', coords: [[28.649, 115.816], [28.652, 115.830], [28.655, 115.844]] }
  ];

  // 路段高峰承压系数（与后端 config.SEGMENT_PRESSURE 一致，保证离线/在线分布一致）
  const PRESSURE = {
    'NC-001': 1.38, 'NC-002': 1.28, 'NC-003': 1.22,
    'NC-004': 1.08, 'NC-005': 1.05, 'NC-006': 0.95,
    'NC-007': 0.78, 'NC-008': 0.90, 'NC-009': 0.62,
    'NC-010': 0.24, 'NC-011': 1.02, 'NC-012': 0.98,
    'NC-013': 0.30, 'NC-014': 0.42, 'NC-015': 0.96,
    'NC-016': 0.58, 'NC-017': 0.35, 'NC-018': 0.26
  };

  // 高峰强度曲线：早高峰 7-9 点，晚高峰 17-19 点，夜间畅行
  function hourFactor(h) {
    const morning = Math.exp(-Math.pow((h - 8.2) / 1.5, 2)) * 1.15;
    const evening = Math.exp(-Math.pow((h - 18.0) / 1.7, 2)) * 1.25;
    const noon = Math.exp(-Math.pow((h - 12.5) / 2.2, 2)) * 0.30;
    return 1.0 + morning + evening + noon;
  }

  // 生成指定日期、指定小时的全路段指标
  function metricsForHour(dateStr, hour) {
    const factor = hourFactor(hour);
    return BASE_SEGMENTS.map(function (seg, idx) {
      const jitter = 0.9 + rand() * 0.22;
      // 按路段承压系数折算高峰强度，与后端合成器口径一致
      const pressure = PRESSURE[seg.id] || 1.0;
      const effFactor = 1 + (factor - 1) * pressure;
      const tpi = Math.max(1.02, Math.min(3.6, effFactor * jitter));
      const avgSpeed = Math.round((seg.freeSpeed / tpi) * 10) / 10;
      const travelTimeS = Math.round((seg.lengthKm / avgSpeed) * 3600);
      const sampleCount = Math.round(120 + factor * 180 * (0.8 + rand() * 0.4));
      const level = levelOf(tpi);
      return {
        id: seg.id, name: seg.name, district: seg.district, roadClass: seg.roadClass,
        lengthKm: seg.lengthKm, speedLimit: seg.speedLimit, freeSpeed: seg.freeSpeed,
        coords: seg.coords, date: dateStr, hour: hour,
        tpi: Math.round(tpi * 100) / 100, avgSpeed: avgSpeed,
        travelTimeS: travelTimeS, sampleCount: sampleCount,
        volume: Math.round(sampleCount * (0.75 + rand() * 0.5)),
        level: level.key, levelLabel: level.label, levelColor: level.color, levelBadge: level.badge,
        direction: seg.tidal === 'west' ? (hour < 13 ? '红谷滩→老城' : '老城→红谷滩') : '双向'
      };
    });
  }

  // 24 小时全市汇总趋势
  function cityTrend(dateStr) {
    const rows = [];
    for (let h = 0; h < 24; h++) {
      const list = metricsForHour(dateStr, h);
      const avgTpi = list.reduce(function (s, r) { return s + r.tpi; }, 0) / list.length;
      const avgSpeed = list.reduce(function (s, r) { return s + r.avgSpeed; }, 0) / list.length;
      const jamCount = list.filter(function (r) { return r.level === 'jam' || r.level === 'heavy'; }).length;
      rows.push({ hour: h, avgTpi: Math.round(avgTpi * 100) / 100, avgSpeed: Math.round(avgSpeed * 10) / 10, jamCount: jamCount });
    }
    return rows;
  }

  const ZONES = ['红谷滩', '东湖', '西湖', '青山湖', '青云谱', '新建', '经开', '高新区'];
  // OD 矩阵（按小时段）：起讫小区出行量
  function odMatrix(period) {
    const scale = period === 'am' ? 1.35 : period === 'pm' ? 1.4 : 0.75;
    const matrix = [];
    ZONES.forEach(function (origin, i) {
      ZONES.forEach(function (dest, j) {
        if (i === j) { matrix.push({ origin: origin, dest: dest, trips: 0 }); return; }
        const crossRiver = (i === 0 || i === 5 || i === 6) !== (j === 0 || j === 5 || j === 6);
        const base = 120 + (i + j) * 25 + rand() * 140;
        const bias = period === 'am' && i === 0 ? 1.5 : period === 'pm' && j === 0 ? 1.5 : 1.0;
        const trips = Math.round(base * scale * bias * (crossRiver ? 1.3 : 1.0));
        matrix.push({ origin: origin, dest: dest, trips: trips, crossRiver: crossRiver });
      });
    });
    return matrix;
  }

  const QUALITY_RULES = [
    { code: 'CL-01', desc: '主键为空或重复', input: 1284300, hit: 1842, action: '剔除重复并隔离' },
    { code: 'CL-02', desc: '时间戳非法或越界', input: 1282458, hit: 963, action: '剔除并计入报告' },
    { code: 'CL-03', desc: '经纬度超出研究区', input: 1281495, hit: 412, action: '剔除并标记批次' },
    { code: 'CL-04', desc: '瞬时速度超限（漂移点）', input: 1281083, hit: 1576, action: '剔除或插值标注' },
    { code: 'CL-05', desc: '速度/流量极值异常', input: 1279507, hit: 628, action: '隔离不参与聚合' },
    { code: 'CL-06', desc: '路网几何无效/孤立节点', input: 4860, hit: 37, action: '转入人工核查清单' },
    { code: 'CL-07', desc: '刷卡进出站时序异常', input: 642300, hit: 509, action: '剔除并计数' },
    { code: 'CL-08', desc: '敏感字段检测与脱敏', input: 1930560, hit: 0, action: '哈希脱敏后入库' }
  ];

  const QA_CASES = [
    {
      keywords: ['拥堵指数', '怎么算', '口径', 'tpi'],
      answer: '拥堵指数 TPI = 自由流速度 V_free ÷ 时段平均速度 V_avg。本演示按 TPI 划分四级：低于 1.3 为畅通，1.3–1.8 为缓行，1.8–2.5 为拥堵，2.5 及以上为严重拥堵；有效样本不足的路段标记为"数据不足"，不参与排名。',
      citations: ['需求文档 3.3 路网建模与交通指标计算', '指标口径说明 v1.0'],
      dataTime: '口径文档 · 不依赖实时数据'
    },
    {
      keywords: ['早高峰', '最堵', '排名', '哪条'],
      answer: '以演示时段 08:00 为例，拥堵指数最高的路段为八一大桥（跨江通道，TPI 2.84，严重拥堵），其次为八一大道（TPI 2.61）与阳明路（TPI 2.42）。跨江通道受潮汐通勤影响明显，建议避开 07:45–09:00 集中出行。',
      citations: ['dws_segment_hourly / 08:00', 'ads_congestion_rank / 08:00'],
      dataTime: '合成数据 · 演示日期 2026-10-14'
    },
    {
      keywords: ['跨江', '八一大桥', '朝阳大桥', '赣江大桥'],
      answer: '三条跨江通道在演示早高峰均呈拥堵状态：八一大桥 TPI 2.84（严重拥堵）、赣江大桥 TPI 2.46（拥堵）、朝阳大桥 TPI 2.18（拥堵）。早高峰以红谷滩往老城方向为主，晚高峰反向特征明显。',
      citations: ['dws_segment_hourly', 'OD 通勤分析 / 早高峰'],
      dataTime: '合成数据 · 演示日期 2026-10-14'
    },
    {
      keywords: ['清洗', '质量', '规则', '对账'],
      answer: '清洗共配置 8 条规则（CL-01 至 CL-08），覆盖主键重复、时间戳、越界坐标、漂移点、极值异常、几何无效、刷卡时序与敏感字段脱敏。对账关系为：输入行数 = 输出行数 + 剔除行数 + 隔离行数，由脚本自动校验。',
      citations: ['需求文档 3.2 数据清洗与质量校验规则', '数据质量报告 / 批次 B20261014-01'],
      dataTime: '批次 B20261014-01'
    },
    {
      keywords: ['数据来源', '隐私', '脱敏', '真实'],
      answer: '系统数据分为三类：公开权威数据（路网、行政区划、公开线路与统计公报）、需申请授权的可选接口（路况与气象）、以及全合成脱敏的轨迹与刷卡明细。页面展示的所有指标均来自合成演示数据，不含任何真实个人或车辆信息。',
      citations: ['需求文档 4.1 数据源总表', '需求文档 4.4 合规与授权边界'],
      dataTime: '数据版本 SYNTH-V1'
    }
  ];

  function answerQuestion(question) {
    const q = String(question || '').trim().toLowerCase();
    if (!q) return { answer: '请输入问题。', citations: [], refused: true, dataTime: '' };
    // 越界与涉敏拒答
    if (/车牌|身份证|手机号|某个人|定位谁|天气预报|明天.*下雨|股票|医疗/.test(q)) {
      return {
        answer: '该问题超出本系统的数据范围或涉及个人敏感信息，我不能提供回答。本系统仅基于合成交通数据回答路网指标、口径说明与数据质量类问题，不包含任何真实个人轨迹或车辆信息。',
        citations: [], refused: true, dataTime: '拒答策略 · 安全边界'
      };
    }
    for (let i = 0; i < QA_CASES.length; i++) {
      const c = QA_CASES[i];
      if (c.keywords.some(function (k) { return q.indexOf(k) !== -1; })) {
        return { answer: c.answer, citations: c.citations, refused: false, dataTime: c.dataTime };
      }
    }
    return {
      answer: '知识库和数据表中暂未匹配到该问题的可靠依据。为避免编造结论，我选择不作答。你可以尝试询问"拥堵指数怎么算""早高峰哪条路最堵""跨江通道情况"或"清洗规则有哪些"。',
      citations: [], refused: true, dataTime: '无命中 · 拒答保护'
    };
  }

  // 统一对外接口
  global.TrafficMock = {
    segments: BASE_SEGMENTS,
    zones: ZONES,
    qualityRules: QUALITY_RULES,
    demoDate: '2026-10-14',
    levelOf: levelOf,
    metricsForHour: metricsForHour,
    cityTrend: cityTrend,
    odMatrix: odMatrix,
    answerQuestion: answerQuestion
  };
})(window);
