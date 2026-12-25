"""学生可见面单页（/learn）：极简学习页，无构建步骤、无外部依赖。

页面只调同源 /learn/api/*（由 student_surface.py 提供），身份由 HttpOnly cookie
`edu_learner` 承载；所有掌握度/动作都来自服务端证据库与策略，页面不自己算分。
"""
from __future__ import annotations

LEARN_PAGE_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>启材 · 学习页</title>
<style>
  :root { --bg:#f7f6f2; --card:#fff; --ink:#1f2328; --muted:#6b7280; --line:#e5e2d9;
          --brand:#2f5d50; --brand-soft:#e3efe9; --warn:#b45309; --bad:#b91c1c; --good:#166534; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font:15px/1.6 -apple-system,"PingFang SC","Noto Sans SC",sans-serif; }
  header { background:var(--brand); color:#fff; padding:14px 20px; display:flex;
           align-items:baseline; gap:12px; flex-wrap:wrap; }
  header h1 { margin:0; font-size:18px; }
  header small { opacity:.85; }
  main { max-width:980px; margin:0 auto; padding:16px; display:grid;
         grid-template-columns:1fr 1fr; gap:14px; }
  @media (max-width:780px) { main { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px;
          padding:14px 16px; }
  .card h2 { margin:0 0 8px; font-size:15px; color:var(--brand); }
  .full { grid-column:1/-1; }
  label { font-size:13px; color:var(--muted); display:block; margin:6px 0 2px; }
  select, input, textarea { width:100%; padding:7px 9px; border:1px solid var(--line);
          border-radius:6px; font:inherit; background:#fff; }
  textarea { min-height:60px; resize:vertical; }
  button { background:var(--brand); color:#fff; border:0; border-radius:6px;
           padding:7px 14px; font:inherit; cursor:pointer; }
  button.ghost { background:#fff; color:var(--brand); border:1px solid var(--brand); }
  button.bad { background:#fff; color:var(--bad); border:1px solid var(--bad); }
  button:disabled { opacity:.5; cursor:default; }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:8px; }
  .bar { height:14px; background:#eee; border-radius:7px; overflow:hidden; }
  .bar > i { display:block; height:100%; background:var(--brand); transition:width .25s; }
  .tag { display:inline-block; padding:1px 8px; border-radius:10px; font-size:12px;
         background:var(--brand-soft); color:var(--brand); margin:2px 4px 2px 0; }
  .tag.hard { background:#fde8e8; color:var(--bad); }
  .tag.soft { background:#fef3c7; color:var(--warn); }
  .muted { color:var(--muted); font-size:13px; }
  .blocked { border-left:3px solid var(--warn); background:#fffbeb; padding:8px 10px;
             border-radius:4px; margin-top:8px; }
  .ok { color:var(--good); } .danger { color:var(--bad); }
  pre.out { background:#f3f4f6; border-radius:6px; padding:8px 10px; font-size:12px;
            overflow:auto; max-height:150px; margin:8px 0 0; white-space:pre-wrap; }
  ul.due { list-style:none; margin:0; padding:0; }
  ul.due li { padding:6px 0; border-bottom:1px dashed var(--line); display:flex;
              justify-content:space-between; gap:8px; align-items:center; }
</style>
</head>
<body>
<header>
  <h1>启材 · 学习页</h1>
  <small id="learner-badge">学习者：…</small>
  <small>匿名学习者 id 存于本机 cookie；掌握度只由作答证据推导</small>
</header>
<main>
  <section class="card full">
    <h2>选一个知识点</h2>
    <select id="kc-select" aria-label="知识点"></select>
    <div id="kc-meta" class="muted" style="margin-top:6px"></div>
    <div id="prereq-tags" style="margin-top:4px"></div>
  </section>

  <section class="card">
    <h2>掌握度</h2>
    <div class="bar"><i id="mastery-bar" style="width:0%"></i></div>
    <div class="row">
      <strong id="mastery-pct">—</strong>
      <span id="mastery-stats" class="muted"></span>
    </div>
    <div id="plan-box" style="margin-top:8px"></div>
  </section>

  <section class="card">
    <h2>到期复习（FSRS-6）</h2>
    <div class="muted" id="due-summary">—</div>
    <ul class="due" id="due-list"></ul>
  </section>

  <section class="card full">
    <h2>这一回合</h2>
    <label for="learner-text">你的问题 / 哪里不懂</label>
    <textarea id="learner-text" placeholder="例如：我不懂为什么这里要提公因式"></textarea>
    <div class="row">
      <button id="btn-plan">要下一步建议</button>
      <span class="muted">只问策略，不生成答案文本</span>
    </div>
    <label for="tutor-text" style="margin-top:10px">导师（或 AI）刚说的回复</label>
    <textarea id="tutor-text" placeholder="把导师刚说的一段话贴进来，检查是否越界披露答案"></textarea>
    <div class="row">
      <select id="turn-correct" style="width:auto">
        <option value="">这回合未作答</option>
        <option value="true">答对了</option>
        <option value="false">答错了</option>
      </select>
      <button id="btn-turn">收下回合（判披露）</button>
    </div>
    <pre class="out" id="turn-out" hidden></pre>
  </section>

  <section class="card full">
    <h2>记一次作答</h2>
    <div class="row">
      <label for="elapsed" style="margin:0">用时（秒，可选）</label>
      <input id="elapsed" type="number" min="0" step="1" placeholder="例如 35" style="width:120px">
      <label for="error-select" style="margin:0">错因（答错时才选）</label>
      <select id="error-select" style="width:auto"></select>
    </div>
    <div class="row">
      <button id="btn-correct">答对了</button>
      <button id="btn-wrong" class="bad">答错了</button>
      <span class="muted" id="attempt-out"></span>
    </div>
  </section>
</main>

<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const state = { kc: null, errors: [], kcNames: {} };

  async function api(path, body) {
    const opt = body === undefined
      ? { credentials: 'same-origin' }
      : { method: 'POST', credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const r = await fetch('/learn/api/' + path, opt);
    const data = await r.json().catch(() => ({ error: 'bad_response' }));
    if (!r.ok) throw new Error(data.error || ('http_' + r.status));
    return data;
  }

  function pct(x) { return Math.round((Number(x) || 0) * 100) + '%'; }

  function renderOverview(d) {
    state.kc = d.kc.id;
    state.errors = d.errors || [];
    $('learner-badge').textContent = '学习者：…' + d.learner_tail;
    // 知识点下拉按模块分组
    const sel = $('kc-select');
    if (sel.options.length === 0) {
      for (const mod of d.modules) {
        const og = document.createElement('optgroup');
        og.label = mod;
        for (const k of d.knowledge_points.filter(x => x.module === mod)) {
          const o = document.createElement('option');
          o.value = k.id; o.textContent = k.name + '（' + k.id + '）';
          og.appendChild(o);
        }
        sel.appendChild(og);
      }
      const es = $('error-select');
      es.innerHTML = '<option value="">（不指定）</option>';
      for (const e of state.errors) {
        const o = document.createElement('option');
        o.value = e.id; o.textContent = e.name + '（' + e.id + '）';
        es.appendChild(o);
      }
    }
    sel.value = d.kc.id;

    $('kc-meta').textContent = d.kc.module + ' · ' + d.kc.definition;
    const ex = (d.kc.examples || []).map(x => '例：' + x).join('　');
    const mis = d.kc.misconception ? '常见错因：' + d.kc.misconception.name : '';
    $('kc-meta').textContent += '　' + ex + (mis ? '　' + mis : '');

    const pt = $('prereq-tags');
    pt.innerHTML = '<span class="muted">先修：</span>';
    if (!d.kc.prereqs.length) pt.innerHTML += '<span class="muted">无（根知识点）</span>';
    for (const p of d.kc.prereqs) {
      const s = document.createElement('span');
      s.className = 'tag ' + p.kind;
      s.textContent = (p.kind === 'hard' ? '硬先修 ' : '软先修 ') + p.name + ' ' + pct(p.mastery);
      pt.appendChild(s);
    }

    const m = d.mastery;
    $('mastery-bar').style.width = pct(m.mastery);
    $('mastery-pct').textContent = '当前掌握度 ' + pct(m.mastery);
    $('mastery-stats').textContent =
      '证据 ' + m.evidence_count + ' 条（作答 ' + m.attempts + '，答对 ' + m.correct +
      '，慢答 ' + m.slow_attempts + '）· ' + m.rules_version +
      ' · 半衰期 ' + m.decay_half_life_days + ' 天';

    const plan = d.plan || {};
    const box = $('plan-box');
    if (plan.action === null && (plan.blocked_by_prereq || []).length) {
      const names = plan.blocked_by_prereq.map(id => (state.kcNames[id] || id)).join('、');
      box.innerHTML = '<div class="blocked"><strong>尚未解锁</strong>：先掌握硬先修 ' +
        names + '（阈值 ' + pct(plan.gate.threshold) + '）。</div>';
      $('btn-plan').disabled = true;
    } else {
      box.innerHTML = '<div>下一步动作：<strong>' + (plan.action || '—') +
        '</strong>（段位 ' + (plan.band || '—') + '）</div>' +
        '<div class="muted">' + (plan.reason || '') + '</div>';
      $('btn-plan').disabled = false;
    }

    const due = d.due;
    $('due-summary').textContent = '共 ' + due.total_cards + ' 张卡，当前到期 ' +
      due.due_count + ' 张' + (due.next_due_at ? '，下次到期 ' +
      new Date(due.next_due_at * 1000).toLocaleString() : '');
    const ul = $('due-list');
    ul.innerHTML = '';
    for (const r of due.due) {
      const li = document.createElement('li');
      const left = document.createElement('span');
      left.textContent = r.name + '（逾期 ' + r.overdue_days + ' 天，保持率 ' +
        pct(r.retrievability) + '）';
      const b = document.createElement('button');
      b.className = 'ghost'; b.textContent = '去复习';
      b.onclick = () => loadOverview(r.kc);
      li.appendChild(left); li.appendChild(b);
      ul.appendChild(li);
    }
    if (due.due.length === 0) {
      const li = document.createElement('li');
      li.className = 'muted'; li.textContent = '暂无到期复习';
      ul.appendChild(li);
    }
  }

  async function loadOverview(kc) {
    try {
      const d = await api('overview' + (kc ? ('?kc=' + encodeURIComponent(kc)) : ''));
      for (const k of d.knowledge_points) state.kcNames[k.id] = k.name;
      renderOverview(d);
    } catch (e) {
      $('kc-meta').textContent = '加载失败：' + e.message;
    }
  }

  $('kc-select').addEventListener('change', (ev) => loadOverview(ev.target.value));

  $('btn-plan').onclick = async () => {
    try {
      const d = await api('plan', { kc: state.kc, learner_text: $('learner-text').value });
      $('plan-box').innerHTML = '<div>下一步动作：<strong>' + (d.plan.action || '—') +
        '</strong>（段位 ' + (d.plan.band || '—') + '）</div><div class="muted">' +
        (d.plan.reason || '') + '</div>';
      await loadOverview(state.kc);
    } catch (e) { $('plan-box').textContent = '出错：' + e.message; }
  };

  $('btn-turn').onclick = async () => {
    const c = $('turn-correct').value;
    try {
      const d = await api('turn', {
        kc: state.kc, learner_text: $('learner-text').value,
        tutor_text: $('tutor-text').value,
        correct: c === '' ? null : (c === 'true'),
      });
      const out = $('turn-out');
      out.hidden = false;
      if (d.turn.error) {
        out.textContent = '未收下：' + d.turn.error + '（先修未掌握：' +
          (d.turn.blocked_by_prereq || []).join('、') + '）';
      } else {
        out.textContent = '披露判定：' + (d.turn.breached ? '越界（已写审计）' : '未越界') +
          '　动作：' + (d.turn.decision && d.turn.decision.action) +
          '　掌握度：' + pct(d.state.mastery);
      }
      await loadOverview(state.kc);
    } catch (e) { $('turn-out').hidden = false; $('turn-out').textContent = '出错：' + e.message; }
  };

  async function attempt(correct) {
    const el = $('elapsed').value;
    const body = { kc: state.kc, correct };
    if (el !== '') body.elapsed = Number(el);
    if (!correct) {
      const err = $('error-select').value;
      if (err) body.error = err;
    }
    try {
      const d = await api('attempt', body);
      const a = d.attempt;
      $('attempt-out').textContent = '已记录：掌握度 ' + pct(a.mastery) +
        (a.slow !== undefined ? ('　用时 ' + a.elapsed + ' 秒，' +
          (a.slow ? '慢答按弱掌握记' : '正常作答')) : '');
      await loadOverview(state.kc);
    } catch (e) { $('attempt-out').textContent = '出错：' + e.message; }
  }
  $('btn-correct').onclick = () => attempt(true);
  $('btn-wrong').onclick = () => attempt(false);

  loadOverview();
})();
</script>
</body>
</html>
"""