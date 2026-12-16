(function () {
  'use strict';
  let current = null, revision = 0, busy = false;
  const button = document.getElementById('cnn-analyze');
  const status = document.getElementById('cnn-status');
  const value = document.getElementById('cnn-value');
  const list = document.getElementById('cnn-recommendations');
  document.addEventListener('cnn-position', function (event) {
    const next = JSON.stringify(event.detail);
    if (current && JSON.stringify(current) === next) return;
    current = JSON.parse(next);
    revision++;
    value.textContent = '';
    list.textContent = '';
    status.textContent = '局面已更新，可点击分析。';
  });
  button.addEventListener('click', async function () {
    if (!current || busy) return;
    const version = revision, snapshot = JSON.parse(JSON.stringify(current));
    busy = true;
    button.disabled = true;
    const selector = document.getElementById('engine-select');
    const engine = selector && selector.value === 'alphazero' ? 'alphazero' : 'cnn';
    status.textContent = engine === 'alphazero' ? '实验四双网络正在搜索…' : 'CNN正在分析…';
    try {
      const job = await API.request('/api/ai', {state:snapshot,engine:engine,analyzeOnly:true});
      const start = Date.now();
      let result;
      do {
        if (version !== revision) return;
        result = await API.request('/api/tasks/' + job.taskId);
        if (result.status === 'done') break;
        if (result.status === 'failed' || result.status === 'stale') throw new Error(result.error || '分析失败');
        await new Promise(resolve => setTimeout(resolve,150));
      } while (Date.now() - start < 60000);
      if (version !== revision) return;
      if (result.status !== 'done') throw new Error('分析超时');
      const info = result.analysis;
      status.textContent = info.model + (info.metadata.initialization_only ? ' · 初始模型，尚非实验四正式双网络' :
        info.metadata.demo ? ' · 演示模型，棋力未经充分评估' : ' · 已加载模型，棋力待评测');
      if (info.search) status.textContent += ' · ' + info.search.simulations + '次模拟，' +
        info.search.elapsed_seconds.toFixed(3) + '秒；概率为' +
        (info.probability_kind === 'search_visit_fraction' ? '搜索访问比例' : info.probability_kind === 'tactical_choice' ? '战术直接选择' : '预算耗尽时的网络先验');
      if (info.search && info.search.proof) {
        status.textContent += (info.search.proof === 'book' ? ' · 终局库命中' : ' · 在线搜索已验证') +
          ' · 最多 ' + info.search.win_in_at_most + ' 手可胜（双方走子合计，需继续按必胜路线走）';
      }
      value.textContent = info.value === null ? '终局，无可推荐动作。' :
        '当前行棋方（' + (info.turn === 1 ? '王' : '大臣') + '）估值：' + info.value.toFixed(3);
      list.textContent = '';
      info.recommendations.slice(0,5).forEach(function (row) {
        const li = document.createElement('li'), m = row.move;
        li.textContent = (m.kind === 'place' ? '放至 ' + m.to :
          m.from + (m.kind === 'eat' ? ' 跳过 ' + m.over + ' → ' : ' → ') + m.to) +
          '：' + (row.probability*100).toFixed(1) + '%';
        const bar = document.createElement('progress');
        bar.max = 1; bar.value = row.probability;
        li.appendChild(bar); list.appendChild(li);
      });
    } catch (error) {
      if (version === revision) status.textContent = error.message;
    } finally { busy = false; button.disabled = false; }
  });
})();
