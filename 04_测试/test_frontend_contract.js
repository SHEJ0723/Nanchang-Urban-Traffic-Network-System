/* ============================================================
   test_frontend_contract.js —— 前端 API 客户端与后端数据契约联调测试
   运行：node 04_测试/test_frontend_contract.js
   ============================================================ */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const clientPath = path.resolve(__dirname, '../01_前端/js/api-client.js');
const sandbox = {
  window: null,
  location: { protocol: 'http:', port: '8000', origin: 'http://127.0.0.1:8000', hostname: '127.0.0.1' },
  fetch: global.fetch,
  setTimeout, clearTimeout, AbortController,
  console,
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(clientPath, 'utf8'), sandbox);
const A = sandbox.ApiClient;

function assert(cond, msg) { if (!cond) throw new Error(msg); }

async function main() {
  const checks = [];
  async function check(name, fn) {
    try { await fn(); checks.push({ name, ok: true }); console.log('PASS', name); }
    catch (e) { checks.push({ name, ok: false, error: e.message }); console.log('FAIL', name, e.message); }
  }

  await check('GET /api/traffic/map -> normalizeMap 字段齐全', async () => {
    const rows = A.normalizeMap(await A.map(8));
    assert(rows.length === 18, '路段数应为 18，实际 ' + rows.length);
    const required = ['id', 'name', 'coords', 'avgSpeed', 'tpi', 'levelColor', 'levelLabel', 'sampleCount', 'lengthKm', 'roadClass', 'direction'];
    required.forEach(k => assert(rows[0][k] !== undefined, '缺少字段 ' + k));
    const levels = new Set(rows.map(r => r.level));
    assert(levels.size >= 4, '08:00 应覆盖至少 4 个拥堵等级，实际 ' + [...levels].join(','));
  });

  await check('GET /api/traffic/trend -> normalizeTrend 字段齐全', async () => {
    const rows = A.normalizeTrend(await A.trend());
    assert(rows.length === 24, '趋势应为 24 小时');
    ['hour', 'avgTpi', 'avgSpeed', 'jamCount'].forEach(k => assert(rows[0][k] !== undefined, '缺少字段 ' + k));
  });

  await check('GET /api/congestion/rank|level-share|alarms', async () => {
    const rank = await A.rank(8, 10);
    const share = await A.levelShare(8);
    const alarms = await A.alarms(8, 1.8);
    assert(rank.length === 10 && rank[0].tpi >= rank[1].tpi, '排名未降序');
    assert(share.reduce((s, x) => s + x.cnt, 0) === 18, '等级构成合计应为 18');
    assert(alarms.length > 0 && alarms[0].threshold === 1.8, '告警字段异常');
  });

  await check('GET /api/traffic/hourly 单路段小时序列', async () => {
    const rows = await A.hourly('?segment_id=NC-001');
    assert(rows.length === 24, '单路段应有 24 小时指标');
  });

  await check('GET /api/od/matrix|flows 与前端热力矩阵映射', async () => {
    const matrix = await A.odMatrix('am');
    const flows = await A.odFlows('pm', 8);
    assert(matrix.length === 64, 'OD 矩阵应为 8x8=64');
    assert(flows.top_flows.length === 8 && flows.cross_river_share.length === 2, 'OD 流向结构异常');
  });

  await check('GET /api/quality/summary 对账与规则', async () => {
    const q = await A.quality();
    assert(q.summary.reconcile_ok === 1, '对账未通过');
    assert(q.rules.length === 8, '应有 8 条规则');
    assert(q.audits.length >= 4, '审计阶段不足');
  });

  await check('POST /api/qa/ask + /api/qa/feedback 问答闭环', async () => {
    const ans = await A.ask('早高峰哪条路最堵？');
    assert(ans.answer && ans.citations.length > 0 && ans.question_id > 0, '问答缺引用或日志ID');
    const refuse = await A.ask('某辆车牌今天去过哪？');
    assert(refuse.refused === true, '越界问题未拒答');
    await A.feedback(ans.question_id, 'up');
  });

  const pass = checks.filter(c => c.ok).length;
  console.log(`\n前端-后端契约测试：${pass}/${checks.length} 通过`);
  if (pass !== checks.length) process.exit(1);
}
main().catch(e => { console.error(e); process.exit(1); });
