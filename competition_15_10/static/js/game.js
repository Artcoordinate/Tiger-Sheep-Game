/* game.js —— 交互状态机（B 负责）
 *
 * 职责：
 *   1. 维护对局状态（棋盘、轮到谁、添子/走子阶段、手牌、选中项、历史）
 *   2. 把点击翻译成「选子 / 走子 / 放子 / 取消」
 *   3. 同步右侧信息面板与结束遮罩
 *   4. 人机模式下驱动 window.AI 应招
 *
 * 不含规则判断，合法性一律问 window.RULES（接口与 A 的 rules.py 对齐）；
 * 不含搜索算法，对手一律问 window.AI（接口与 D 的 rule_based.py 对齐）。
 */
(function () {
  'use strict';

  const L = window.BOARD_LAYOUT;
  const R = window.RULES;

  const canvas = document.getElementById('board');
  const view = new BoardView(canvas);

  const el = {
    turnCard: document.getElementById('turn-card'),
    turnDot: document.getElementById('turn-dot'),
    turnText: document.getElementById('turn-text'),
    minister: document.getElementById('stat-minister'),
    hand: document.getElementById('stat-hand'),
    ply: document.getElementById('stat-ply'),
    eaten: document.getElementById('stat-eaten'),
    hint: document.getElementById('hint'),
    btnRestart: document.getElementById('btn-restart'),
    btnUndo: document.getElementById('btn-undo'),
    modeSelect: document.getElementById('mode-select'),
    engineSelect: document.getElementById('engine-select'),
    recordList: document.getElementById('record-list'),
    recordCount: document.getElementById('record-count'),
    recordEmpty: document.getElementById('record-empty'),
    archiveCount: document.getElementById('archive-count'),
    btnReplayExit: document.getElementById('btn-replay-exit'),
    btnExportSgf: document.getElementById('btn-export-sgf'),
    btnImportSgf: document.getElementById('btn-import-sgf'),
    btnExportAll: document.getElementById('btn-export-all'),
    fileInput: document.getElementById('file-input'),
    overlay: document.getElementById('overlay'),
    overIcon: document.getElementById('over-icon'),
    overTitle: document.getElementById('over-title'),
    overDesc: document.getElementById('over-desc'),
    overRestart: document.getElementById('over-restart'),
  };

  let state = null;
  let mode = 'ai';              // 'ai' 电脑执大臣 | 'ai-king' 电脑执王 | 'human' 真人双人
  let aiBusy = false;           // 电脑思考中，锁住鼠标
  let seq = 0;                  // 对局代数，用来作废旧的对局定时器

  let aiEnabled = false;        // 本局有没有电脑对手（false = 真人双人）
  let humanSide = R.KING;       // 人执哪一方
  let aiSide = R.MIN;           // 电脑执哪一方

  const ARCHIVE_KEY = 'tiger_sheep_archive_rules_20261209';
  let records = [];             // 当前这一局的着法（棋谱侧栏用）
  let replayIndex = -1;         // >= 0 表示正在回看第 N 手
  let archive = loadArchive();  // 已存进 localStorage 的完整对局

  /* 按右上角下拉推导「谁执哪一方」。王先走，所以电脑执王时开局就轮到它。 */
  function applyMode() {
    mode = el.modeSelect ? el.modeSelect.value : 'ai';
    aiEnabled = (mode === 'ai' || mode === 'ai-king');
    aiSide = (mode === 'ai-king') ? R.KING : R.MIN;
    humanSide = (aiSide === R.KING) ? R.MIN : R.KING;
  }

  /* 演示 / 截图入口用：强制本地双人，不触发电脑 */
  function forceHuman() {
    mode = 'human';
    aiEnabled = false;
  }

  function sideName(side) {
    return side === R.KING ? '王' : '大臣';
  }

  /* ---------------------------------------------------------- 状态 */
  async function newGame(event) {
    aiBusy = false;
    seq++;
    applyMode();
    const generation = seq;
    if(!event && localStorage.getItem('tiger_live_mode')){el.modeSelect.value=localStorage.getItem('tiger_live_mode');applyMode();}
    localStorage.setItem('tiger_live_mode',mode);
    records = [];
    replayIndex = -1;

    state = {
      board: L.initBoard.slice(),
      turn: R.RULE.firstPlayer,     // A 的规则：王先走
      phase: 1,                     // 1 = 添子阶段
      inHand: L.sheepInHand,        // 大臣手里还有 15 枚
      captured: 0,                  // 已被王吃掉的大臣数
      ply: 0,
      selected: -1,
      targets: [],
      lastMove: null,
      history: [],
      over: false,
      result: null,
      reason: '',
      archived: false,
    };

    aiBusy = true;
    try {
      const saved = !event && localStorage.getItem('tiger_active_rules_20261209');
      let response;
      if(saved){try{response=await API.request('/api/live/'+saved);}catch(_){}}
      if(!response) response=await API.request('/api/live/new',{});
      if(generation!==seq) return;
      Object.assign(state,response.state);
      let replay={board:L.initBoard.slice(),turn:R.KING,phase:1,inHand:L.sheepInHand,captured:0,ply:0,sheepPrevious:{},sheepBeforePrevious:{}};
      for(const obj of response.state.playedMoves||[]){
        const side=replay.turn===R.KING?'king':'minister';
        replay=R.applyMove(replay,obj);
        records.push(Object.assign({},obj,{side,after:JSON.parse(JSON.stringify(replay))}));
      }
      localStorage.setItem('tiger_active_rules_20261209',state.gameId);
      aiBusy=false;
    } catch(error){aiBusy=false;setHint(error.message,true);return;}
    hideOverlay();
    setHint(hintForTurn());
    render();
    renderRecords();
    updateArchiveUI();
    if(state.over){state.archived=true;finish(state.winner,state.reason);}else maybeAI();
  }

  function applyToState(mv) {
    const nx = R.applyMove(state, mv);
    state.board = nx.board;
    state.phase = nx.phase;
    state.inHand = nx.inHand;
    state.captured = nx.captured;
    state.turn = nx.turn;
    state.ply = nx.ply;
    state.lastMove = nx.lastMove;
    state.sheepPrevious = nx.sheepPrevious;state.sheepBeforePrevious=nx.sheepBeforePrevious;
  }

  function snapshot() {
    return {
      board: state.board.slice(),
      turn: state.turn,
      phase: state.phase,
      inHand: state.inHand,
      captured: state.captured,
      ply: state.ply,
      lastMove: state.lastMove,
      sheepPrevious: Object.assign({},state.sheepPrevious||{}),
      sheepBeforePrevious:Object.assign({},state.sheepBeforePrevious||{}),
      gameId: state.gameId, revision:state.revision,
    };
  }

  function restore(prev) {
    state.board = prev.board;
    state.turn = prev.turn;
    state.phase = prev.phase;
    state.inHand = prev.inHand;
    state.captured = prev.captured;
    state.ply = prev.ply;
    state.lastMove = prev.lastMove;
    state.sheepPrevious = prev.sheepPrevious;state.sheepBeforePrevious=prev.sheepBeforePrevious;
    state.selected = -1;
    state.targets = [];
    state.over = false;
  }

  function hintForTurn() {
    if (aiEnabled && state.turn === aiSide) {
      return '轮到电脑（' + sideName(aiSide) + '）。';
    }
    if (state.phase === 1 && state.turn === R.MIN) {
      return '添子阶段：点任意空点放下大臣（手里还有 ' + state.inHand + ' 枚）。';
    }
    if (state.turn === R.KING) {
      return '轮到王：点黑子选中，绿圈是普通移动，红圈是跳吃。';
    }
    return '轮到大臣：点白子选中，再点绿圈移动。';
  }

  /* ---------------------------------------------------------- 渲染 */
  function render() {
    view.setState(state);
    displayClocks();
    document.dispatchEvent(new CustomEvent('cnn-position', {detail: snapshot()}));

    el.minister.textContent = R.count(state.board, R.MIN);
    el.hand.textContent = state.inHand;
    el.ply.textContent = state.ply;
    el.eaten.textContent = state.captured;

    const isKing = state.turn === R.KING;
    const who = aiEnabled ? (state.turn === aiSide ? ' · 电脑' : ' · 你') : '';
    el.turnText.textContent = (isKing ? '黑方 · 王' : '白方 · 大臣') + who;
    el.turnDot.className = 'turn-dot' + (isKing ? ' king' : '');
    el.turnCard.className = 'turn-card' + (isKing ? ' active-king' : '');

    el.btnUndo.disabled = !!state.gameId || state.history.length === 0 ||
      (aiEnabled && humanSide !== R.RULE.firstPlayer && state.history.length < 2);
  }

  function setHint(text, warn) {
    el.hint.textContent = text;
    el.hint.className = 'hint' + (warn ? ' warn' : '');
  }

  function clearSel() {
    state.selected = -1;
    state.targets = [];
    render();
  }

  /* ---------------------------------------------------------- 走子 */
  async function doMove(move) {
    const generation = seq;
    aiBusy = true;
    let response;
    try {
      response = await API.request("/api/move", {state: snapshot(), move});
    } catch (error) {
      if (generation === seq) { aiBusy = false; setHint(error.message, true); }
      return;
    }
    if (generation !== seq) return;
    aiBusy = false;
    state.history.push(snapshot());

    const mover = state.turn;
    const next = response.state;

    state.board = next.board;
    state.phase = next.phase;
    state.inHand = next.inHand;
    state.captured = next.captured;
    state.turn = next.turn;
    state.ply = next.ply;
    state.lastMove = next.lastMove;
    state.sheepPrevious = next.sheepPrevious;state.sheepBeforePrevious=next.sheepBeforePrevious;
    state.gameId=next.gameId;state.revision=next.revision;state.clocks=next.clocks;
    state.win_reason=next.win_reason;
    state.selected = -1;
    state.targets = [];

    replayIndex = -1;
    records.push({
      side: mover === R.KING ? 'king' : 'minister',
      kind: move.kind,
      from: move.from,
      over: move.over,
      to: move.to,
      after: snapshot(),
    });
    renderRecords();

    view.pulseAt(move.to);

    if (move.kind === 'place') {
      setHint('大臣放到 ' + move.to + ' 号点，手里还剩 ' + state.inHand + ' 枚。'
        + (state.phase === 2 ? '15 枚已放完，进入走子阶段。' : ''));
    } else if (move.kind === 'eat') {
      setHint('王跳过 ' + move.over + ' 号点的大臣落到 ' + move.to
        + ' 号点，累计吃掉 ' + state.captured + ' / ' + R.RULE.kingWinWhenCaptured + ' 枚。');
    } else {
      setHint((mover === R.KING ? '王' : '大臣') + '从 ' + move.from + ' 移到 ' + move.to + ' 号点。');
    }

    render();
    checkEnd();
    if (!state.over) maybeAI();
  }

  /* ---------------------------------------------------------- 电脑应招 */
  function maybeAI() {
    if (!aiEnabled || state.over) return;
    if (state.turn !== aiSide) return;
    if (!window.AI) return;

    aiBusy = true;
    setHint('电脑（' + sideName(aiSide) + '）正在思考…');

    const my = seq;
    // 加一点延迟，让“AI 思考”在白板上看得出来
    setTimeout(async function () {
      if (my !== seq) return;          // 期间点过重新开始 / 换模式，作废
      if (!state || state.over) { aiBusy = false; return; }
      try {
        const mv = await window.AI.chooseMove(snapshot(), engineName());
        if (my !== seq) return;
        aiBusy = false;
        if (!mv) { checkEnd(); return; }
        await doMove(mv);
      } catch (error) {
        if (my !== seq) return;
        aiBusy = false;
        setHint(error.message + '；可悔棋或重新开始。', true);
      }
    }, 360);
  }

  function checkEnd() {
    const res = R.checkEnd(state);
    if (res) finish(res.winner, res.reason);
  }

  function finish(winner, desc) {
    state.over = true;
    state.winner = winner;
    state.selected = -1;
    state.targets = [];
    state.win_reason = state.win_reason || (state.captured>=11 ? 'capture_11' : (winner===R.MIN ? 'kings_trapped' : 'white_stalemate'));
    state.result = winner === R.KING ? 'king_win'
      : (winner === R.MIN ? 'minister_win' : 'draw');
    state.reason = desc;
    archiveGame();
    render();

    if (winner === R.KING) {
      el.overIcon.textContent = '♔';
      el.overTitle.textContent = '王 方 获 胜';
      setHint('王方获胜。');
    } else if (winner === R.MIN) {
      el.overIcon.textContent = '♙';
      el.overTitle.textContent = '大 臣 方 获 胜';
      setHint('大臣方获胜。');
    } else {
      el.overIcon.textContent = '½';
      el.overTitle.textContent = '和  棋';
      setHint('和棋。');
    }
    el.overDesc.textContent = desc;
    el.overlay.classList.remove('hidden');
  }

  function hideOverlay() {
    el.overlay.classList.add('hidden');
  }

  /* ---------------------------------------------------------- 点击 */
  canvas.addEventListener('click', function (e) {
    if (!state || state.over || aiBusy || (aiEnabled && state.turn !== humanSide)) return;
    if (replayIndex >= 0) {
      setHint('正在回看第 ' + (replayIndex + 1) + ' 手，点棋谱栏上方「回到当前」继续对局。', true);
      return;
    }

    const idx = view.hitTest(e.clientX, e.clientY);

    // 点到盘外或过远
    if (idx < 0) {
      clearSel();
      return;
    }

    // 1. 落到已高亮的点 → 走这一步
    for (let i = 0; i < state.targets.length; i++) {
      if (state.targets[i].to === idx) {
        doMove(state.targets[i]);
        return;
      }
    }

    // 2. 添子阶段：点空点直接放下大臣
    if (state.phase === 1 && state.turn === R.MIN) {
      if (state.board[idx] === R.EMPTY) {
        doMove({ kind: 'place', from: -1, over: -1, to: idx });
      } else {
        setHint('这个点上已经有棋子了，挑一个空点放。', true);
        clearSel();
      }
      return;
    }

    // 3. 选中自己的棋子
    if (state.board[idx] === state.turn) {
      const moves = R.movesOf(state, idx);
      state.selected = idx;
      state.targets = moves;
      if (moves.length === 0) {
        setHint(idx + ' 号点的这枚棋子当前无路可走，换一枚试试。', true);
      } else if (moves.some(function (m) { return m.kind === 'eat'; })) {
        setHint('已选中 ' + idx + ' 号点——红圈是跳吃落点，绿圈是普通移动。');
      } else {
        setHint('已选中 ' + idx + ' 号点，点击绿圈落子。');
      }
      render();
      return;
    }

    // 4. 点到对方棋子 / 别处 → 取消
    if (state.selected >= 0) {
      setHint('这里不能落子，已取消选择。', true);
    }
    clearSel();
  });

  /* ---------------------------------------------------------- 棋谱 */
  function engineName() {
    return el.engineSelect ? el.engineSelect.value : 'rule_based';
  }

  function engineLabel() {
    return {mcts:'MCTS',cnn:'CNN',alphazero:'终局库 + Alpha-Beta + MCTS',rule_based:'Alpha-Beta'}[engineName()] || engineName();
  }

  function describeMove(rec) {
    if (rec.kind === 'place') return '放 ' + rec.to;
    if (rec.kind === 'eat') return rec.from + ' ×' + rec.over + ' → ' + rec.to;
    return rec.from + ' → ' + rec.to;
  }

  function renderRecords() {
    if (!el.recordList) return;
    el.recordCount.textContent = records.length + ' 手';
    if (el.recordEmpty) el.recordEmpty.hidden = records.length > 0;
    if (el.btnReplayExit) el.btnReplayExit.classList.toggle('hidden', replayIndex < 0);

    const frag = document.createDocumentFragment();
    for (let i = 0; i < records.length; i++) {
      const rec = records[i];
      const li = document.createElement('li');
      li.className = 'record-item' + (i === replayIndex ? ' active' : '');
      li.dataset.index = String(i);

      const no = document.createElement('b');
      no.textContent = String(i + 1);

      const side = document.createElement('span');
      side.className = 'rec-side ' + (rec.side === 'king' ? 'king' : 'min');
      side.textContent = rec.side === 'king' ? '王' : '臣';

      const mv = document.createElement('span');
      mv.className = 'rec-move';
      mv.textContent = describeMove(rec);

      li.appendChild(no);
      li.appendChild(side);
      li.appendChild(mv);
      frag.appendChild(li);
    }
    el.recordList.innerHTML = '';
    el.recordList.appendChild(frag);
  }

  function showReplay(index) {
    if (index < 0 || index >= records.length) return;
    replayIndex = index;
    const snap = records[index].after;
    document.dispatchEvent(new CustomEvent('cnn-position', {detail: snap}));
    view.setState({
      board: snap.board, turn: snap.turn, phase: snap.phase,
      inHand: snap.inHand, captured: snap.captured, ply: snap.ply,
      lastMove: snap.lastMove, selected: -1, targets: [],
    });
    setHint('回看第 ' + (index + 1) + ' 手：'
      + (records[index].side === 'king' ? '王 ' : '大臣 ') + describeMove(records[index]));
    renderRecords();
  }

  function exitReplay() {
    if (replayIndex < 0) return;
    replayIndex = -1;
    document.dispatchEvent(new CustomEvent('cnn-position', {detail: snapshot()}));
    view.setState(state);
    setHint(hintForTurn());
    renderRecords();
  }

  /* ---------------------------------------------------------- 存档 */
  function loadArchive() {
    try {
      const raw = localStorage.getItem(ARCHIVE_KEY);
      const list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list : [];
    } catch (error) {
      return [];
    }
  }

  function saveArchive() {
    try {
      localStorage.setItem(ARCHIVE_KEY, JSON.stringify(archive));
    } catch (error) {
      setHint('本地存档失败，浏览器可能禁用了 localStorage。', true);
    }
  }

  function currentGame() {
    const aiLabel = '电脑（' + engineLabel() + '）';
    return {
      version: 1,game_id:state.gameId||null,
      engine: engineName(),
      mode: mode,
      humanSide: aiEnabled ? (humanSide === R.KING ? 'king' : 'minister') : null,
      result: state.result,
      win_reason:state.win_reason||'',rule_id:'rules-20261209-third-repeat',loser: state.win_reason==='timeout'||state.win_reason==='resign' ? (state.result==='king_win'?2:1) : null,
      reason: state.reason || '',
      date: today(),
      blackName: aiEnabled && aiSide === R.KING ? aiLabel : '玩家',
      whiteName: aiEnabled && aiSide === R.MIN ? aiLabel : '玩家',
      moves: records.map(function (rec) {
        return { side: rec.side, kind: rec.kind, from: rec.from, over: rec.over, to: rec.to };
      }),
    };
  }

  function archiveGame() {
    if (!records.length || state.archived || (state.gameId && archive.some(g=>g.game_id===state.gameId))) return;
    state.archived = true;
    archive.push(currentGame());
    saveArchive();
    updateArchiveUI();
  }

  function updateArchiveUI() {
    if (el.archiveCount) el.archiveCount.textContent = String(archive.length);
    if (el.btnExportAll) {
      el.btnExportAll.textContent = '导出全部棋谱（' + archive.length + ' 局）';
    }
  }

  /* ---------------------------------------------------------- 导入导出 */
  function today() {
    return new Date().toISOString().slice(0, 10);
  }

  function stamp() {
    const d = new Date();
    const pad = function (n) { return String(n).padStart(2, '0'); };
    return '' + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate())
      + '_' + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds());
  }

  function download(filename, text) {
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1200);
  }

  function exportCurrent() {
    if (!records.length) {
      setHint('还没落子，先下一局再导出。', true);
      return;
    }
    download('国王与大臣棋_' + stamp() + '.sgf', SGF.gameToSGF(currentGame()));
    setHint('已导出本局 ' + records.length + ' 手。');
  }

  function exportAll() {
    if (!archive.length) {
      setHint('棋谱库还是空的，下完一局会自动存进去。', true);
      return;
    }
    download('国王与大臣棋_棋谱库_' + archive.length + '局_' + stamp() + '.sgf',
      SGF.archiveToSGF(archive));
    setHint('已导出 ' + archive.length + ' 局棋谱。');
  }

  function sameMove(a, b) {
    if (a.kind !== b.kind || a.to !== b.to) return false;
    if (a.kind !== 'place' && a.from !== b.from) return false;
    if (a.kind === 'eat' && a.over !== b.over) return false;
    return true;
  }

  function importGame(game) {
    seq++;
    aiBusy = false;
    mode = 'human';
    aiEnabled = false;
    if (el.modeSelect) el.modeSelect.value = 'human';
    records = [];
    replayIndex = -1;

    state = {
      board: L.initBoard.slice(),
      turn: R.RULE.firstPlayer,
      phase: 1,
      inHand: L.sheepInHand,
      captured: 0,
      ply: 0,
      selected: -1,
      targets: [],
      lastMove: null,
      history: [],
      over: false,
      result: null,
      reason: '',
      archived: true,
    };

    let failed = -1;
    for (let i = 0; i < game.moves.length; i++) {
      const raw = game.moves[i];
      const mv = { kind: raw.kind, from: raw.from, over: raw.over, to: raw.to };
      const legal = R.legalMoves(state).some(function (m) { return sameMove(m, mv); });
      if (!legal || raw.side !== (state.turn===R.KING?'king':'minister')) { failed = i; break; }

      const before = snapshot();
      applyToState(mv);
      state.history.push(before);
      records.push({
        side: raw.side === 'king' ? 'king' : 'minister',
        kind: mv.kind, from: mv.from, over: mv.over, to: mv.to,
        after: snapshot(),
      });
    }

    hideOverlay();
    const res = R.checkEnd(state);
    if (res) {
      state.over = true;
      state.result = res.winner === R.KING ? 'king_win'
        : (res.winner === R.MIN ? 'minister_win' : 'draw');
      state.reason = res.reason || '';
    }

    if(!res && ['timeout','resign'].includes(game.win_reason)){state.result=game.result;state.reason=game.reason;state.win_reason=game.win_reason;}
    state.over=true;
    render();
    renderRecords();
    updateArchiveUI();

    if (failed >= 0) {
      setHint('棋谱第 ' + (failed + 1) + ' 手不合法，已停在前 ' + records.length + ' 手。', true);
    } else if (records.length) {
      showReplay(records.length - 1);
      setHint('已导入 ' + records.length + ' 手（引擎：' + (game.engine || '未知') + '）。'
        + '点任意一手回看，或点「回到当前」接着下。');
    } else {
      setHint('这份棋谱里没有可重放的走法。', true);
    }
  }

  function importText(text) {
    const games = SGF.parseSGF(text);
    if (!games.length) {
      setHint('没读到棋谱：文件为空，或不是本程序导出的 SGF。', true);
      return;
    }
    importGame(games[0]);
  }

  /* ---------------------------------------------------------- 按钮 */
  el.btnRestart.addEventListener('click', newGame);
  el.overRestart.addEventListener('click', newGame);

  if (el.modeSelect) {
    el.modeSelect.addEventListener('change', function () {
      if (location.hash) history.replaceState(null, '', location.pathname);
      newGame(true);
    });
  }

  el.btnUndo.addEventListener('click', function () {
    if (state.gameId || aiBusy || !state.history.length) return;
    // 电脑先手的开局一步不可单独撤销，否则退回无法操作的电脑回合。
    if (aiEnabled && humanSide !== R.RULE.firstPlayer && state.history.length < 2) return;

    replayIndex = -1;
    let undone = 0;
    restore(state.history.pop());
    undone++;
    // 人机模式下退回人类回合：电脑一步 + 人类一步一起撤
    if (aiEnabled && state.turn !== humanSide && state.history.length) {
      restore(state.history.pop());
      undone++;
    }
    // 棋谱跟着回退，不然侧栏会留着已经撤掉的着法
    if (undone > 0 && records.length) records.length = Math.max(0, records.length - undone);

    hideOverlay();
    setHint('已悔棋，回到第 ' + state.ply + ' 手。' + hintForTurn().replace(/^.*?：/, ''));
    render();
    renderRecords();
  });

  /* ---------------------------------------------------------- 棋谱与导入导出 */
  if (el.engineSelect) {
    el.engineSelect.addEventListener('change', function () {
      setHint('算法切到 ' + engineLabel() + '，下一步电脑应招开始生效。');
    });
  }

  if (el.recordList) {
    el.recordList.addEventListener('click', function (e) {
      const item = e.target && e.target.closest ? e.target.closest('.record-item') : null;
      if (!item) return;
      showReplay(parseInt(item.dataset.index, 10));
    });
  }

  if (el.btnReplayExit) {
    el.btnReplayExit.addEventListener('click', exitReplay);
  }

  if (el.btnExportSgf) {
    el.btnExportSgf.addEventListener('click', exportCurrent);
  }

  if (el.btnExportAll) {
    el.btnExportAll.addEventListener('click', exportAll);
  }

  if (el.btnImportSgf && el.fileInput) {
    el.btnImportSgf.addEventListener('click', function () {
      el.fileInput.click();
    });
    el.fileInput.addEventListener('change', function (e) {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = function () {
        importText(String(reader.result || ''));
      };
      reader.onerror = function () {
        setHint('读取文件失败，换个 .sgf 或 .txt 再试。', true);
      };
      reader.readAsText(file, 'utf-8');
      e.target.value = '';
    });
  }

  function displayClocks(){
    const box=document.getElementById('live-clocks');
    if(!box || !state) return;
    if(!state.gameId){box.textContent='棋谱只读回放（无计时）';return;}
    const fmt=ms=>{const v=Math.ceil(ms/1000);return Math.floor(v/60)+':'+String(v%60).padStart(2,'0');};
    const c=state.clocks||{'1':900000,'2':600000};
    box.textContent='王剩余 '+fmt(c['1'])+' ｜ 大臣剩余 '+fmt(c['2'])+'（后端累计计时）';
  }
  setInterval(async function(){
    if(!state || !state.gameId) return;
    const key=state.gameId, generation=seq;
    try{
      const response=await API.request('/api/live/'+key);
      if(generation!==seq || state.gameId!==key)return;
      state.clocks=response.state.clocks;displayClocks();
      if(response.state.over && !state.over){
        seq++;aiBusy=false;state.win_reason=response.state.win_reason;
        state.revision=response.state.revision;
        finish(response.state.winner,response.state.reason);
      }
    }catch(error){setHint(error.message,true);}
  },1000);
  const resignButton=document.getElementById('live-resign');
  if(resignButton) resignButton.addEventListener('click',async function(){
    if(!state || state.over || !state.gameId)return;
    const generation=seq;
    try{
      const response=await API.request('/api/live/'+state.gameId+'/resign',{player:aiEnabled?humanSide:state.turn});
      if(generation!==seq)return;
      seq++;aiBusy=false;state.win_reason=response.state.win_reason;
      finish(response.state.winner,response.state.reason);
    }catch(error){setHint(error.message,true);}
  });

  /* ---------------------------------------------------------- 启动 */
  newGame();
})();
