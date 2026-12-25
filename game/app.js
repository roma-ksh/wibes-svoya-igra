/* Своя игра · Wibes QA Regress · Итоги 2026
   Локальная игра на Mac: несколько раундов, экран перерыва, админка вопросов.
   Всё хранится в localStorage браузера; сервер не нужен. */
(() => {
  const QUIZ_DEFAULT = window.QUIZ;
  if (!QUIZ_DEFAULT) return;

  const CONTENT_KEY = 'wibes-quiz-content-v1';
  const STATE_KEY = 'wibes-regress-svoya-igra-2026-v3';
  const TEAM_COLORS = ['#bde5c5', '#00c3d0', '#ffcc00', '#ff2d55', '#34c759', '#a78bfa', '#ff9f43'];
  const VALUES = [100, 200, 300, 400, 500];

  const clone = (obj) => JSON.parse(JSON.stringify(obj));
  const isHttp = location.protocol === 'http:' || location.protocol === 'https:';
  let adminKey = '';
  try { adminKey = localStorage.getItem('wibes-admin-key') || ''; } catch (e) {}

  /* ---------- Нормализация контента ---------- */
  function normalizeQuestions(qs) {
    const out = {};
    VALUES.forEach((v) => {
      const src = (qs && (qs[v] || qs[String(v)])) || {};
      out[v] = {
        q: String(src.q || ''),
        a: String(src.a || ''),
        fact: String(src.fact || ''),
        meme: String(src.meme || ''),
        image: String(src.image || ''),
      };
    });
    return out;
  }

  function hasQuestion(item) {
    if (!item) return false;
    return Boolean(String(item.q || '').trim() || String(item.image || '').trim());
  }

  function normalizeContent(raw) {
    if (!raw || !Array.isArray(raw.rounds) || !raw.rounds.length) {
      throw new Error('Нет раундов');
    }
    const participants = Array.isArray(raw.participants) && raw.participants.length
      ? raw.participants
      : QUIZ_DEFAULT.participants;
    return {
      title: String(raw.title || 'Своя игра'),
      participants: participants.map((p, i) => ({
        id: String(p.id || `player-${i + 1}`),
        name: String(p.name || `Игрок ${i + 1}`),
      })),
      rounds: raw.rounds.map((r, ri) => ({
        id: String(r.id || `round-${ri + 1}`),
        name: String(r.name || `Раунд ${ri + 1}`),
        subtitle: String(r.subtitle || ''),
        categories: (r.categories || []).map((c, ci) => ({
          id: String(c.id || `cat-${ri + 1}-${ci + 1}-${Date.now()}`),
          title: String(c.title || `Тема ${ci + 1}`),
          color: String(c.color || TEAM_COLORS[ci % TEAM_COLORS.length]),
          questions: normalizeQuestions(c.questions),
        })),
      })),
    };
  }

  function loadContent() {
    try {
      const raw = localStorage.getItem(CONTENT_KEY);
      if (raw) return normalizeContent(JSON.parse(raw));
    } catch (e) { /* fallback */ }
    return normalizeContent(clone(QUIZ_DEFAULT));
  }

  let content = loadContent();

  function defaultState() {
    return {
      teams: content.participants.map((p) => ({ id: p.id, name: p.name, score: 0 })),
      opened: [],
      currentRound: 0,
    };
  }

  function loadState() {
    try {
      const raw = localStorage.getItem(STATE_KEY);
      if (!raw) return defaultState();
      const parsed = JSON.parse(raw);
      if (!parsed || !Array.isArray(parsed.teams) || !parsed.teams.length) return defaultState();
      const teams = parsed.teams.map((t, i) => ({
        id: String(t.id || (content.participants[i] && content.participants[i].id) || `player-${i + 1}`),
        name: String(t.name || (content.participants[i] && content.participants[i].name) || `Игрок ${i + 1}`),
        score: Number(t.score) || 0,
      }));
      return {
        teams,
        opened: Array.isArray(parsed.opened) ? parsed.opened.map(String) : [],
        currentRound: Math.max(0, Math.min(content.rounds.length - 1, Number(parsed.currentRound) || 0)),
      };
    } catch (e) {
      return defaultState();
    }
  }

  let state = loadState();
  let currentQuestion = null;
  let buzzIndex = null;
  let questionResolved = false;
  let statusMessage = '';
  let triedPlayers = new Set();
  let buzzRound = null;
  let buzzTimer = null;
  let breakMode = null;
  let adminRoundIndex = 0;
  let contentSaveTimer = null;

  /* ---------- DOM ---------- */
  const board = document.getElementById('board');
  const scoreboard = document.getElementById('scoreboard');
  const modal = document.getElementById('modal');
  const modalCat = document.getElementById('modalCat');
  const modalValue = document.getElementById('modalValue');
  const modalQuestion = document.getElementById('modalQuestion');
  const modalImageWrap = document.getElementById('modalImageWrap');
  const modalImage = document.getElementById('modalImage');
  const modalAnswer = document.getElementById('modalAnswer');
  const answerMain = document.getElementById('answerMain');
  const awardValue = document.getElementById('awardValue');
  const awardTeams = document.getElementById('awardTeams');
  const awardBox = awardTeams ? awardTeams.closest('.award') : null;
  const buzzTeams = document.getElementById('buzzTeams');
  const buzzResult = document.getElementById('buzzResult');
  const buzzNote = document.getElementById('buzzNote');
  const verdict = document.getElementById('verdict');
  const resetBtn = document.getElementById('resetBtn');
  const breakBtn = document.getElementById('breakBtn');
  const adminBtn = document.getElementById('adminBtn');
  const roundLabel = document.getElementById('roundLabel');
  const roundName = document.getElementById('roundName');
  const roundSubtitle = document.getElementById('roundSubtitle');
  const roundProgress = document.getElementById('roundProgress');
  const roundProgressBar = document.getElementById('roundProgressBar');
  const breakScreen = document.getElementById('breakScreen');
  const breakKicker = document.getElementById('breakKicker');
  const breakTitle = document.getElementById('breakTitle');
  const breakText = document.getElementById('breakText');
  const breakStandings = document.getElementById('breakStandings');
  const nextRoundBtn = document.getElementById('nextRoundBtn');
  const adminModal = document.getElementById('adminModal');
  const adminRounds = document.getElementById('adminRounds');
  const adminEditor = document.getElementById('adminEditor');
  const adminPlayers = document.getElementById('adminPlayers');
  const adminMsg = document.getElementById('adminMsg');
  const adminClose = document.getElementById('adminClose');
  const linksBtn = document.getElementById('linksBtn');
  const exportBtn = document.getElementById('exportBtn');
  const importFile = document.getElementById('importFile');
  const resetContentBtn = document.getElementById('resetContentBtn');

  /* ---------- Сохранение ---------- */
  function saveState() {
    try { localStorage.setItem(STATE_KEY, JSON.stringify(state)); } catch (e) { /* ignore */ }
  }

  function saveContentNow() {
    try { localStorage.setItem(CONTENT_KEY, JSON.stringify(content)); } catch (e) { /* ignore */ }
  }

  function saveContentDebounced() {
    clearTimeout(contentSaveTimer);
    contentSaveTimer = setTimeout(saveContentNow, 250);
  }

  function saveAll() {
    saveState();
    saveContentNow();
  }

  function adminHeaders(extra) {
    return {
      'Content-Type': 'application/json',
      ...(adminKey ? { 'X-Admin-Key': adminKey } : {}),
      ...(extra || {}),
    };
  }

  function hostPost(path, body) {
    if (!isHttp) return Promise.resolve();
    return fetch(path, {
      method: 'POST',
      headers: adminHeaders(),
      body: JSON.stringify(body),
    }).catch(() => {});
  }

  async function checkAdminKey() {
    if (!isHttp) return true;
    try {
      const r = await fetch('/api/admin/check', { headers: adminHeaderOnly() });
      if (r.status === 404) return true; // старый сервер без защиты
      return r.ok;
    } catch (e) {
      return true;
    }
  }

  function adminHeaderOnly() {
    return adminKey ? { 'X-Admin-Key': adminKey } : {};
  }

  async function ensureAdminKey() {
    if (!isHttp) return;
    if (await checkAdminKey()) return;
    while (true) {
      const entered = (prompt('Введите токен ведущего:') || '').trim();
      if (!entered) return;
      adminKey = entered;
      if (await checkAdminKey()) {
        try { localStorage.setItem('wibes-admin-key', adminKey); } catch (e) {}
        return;
      }
      alert('Неверный токен ведущего');
    }
  }

  function syncScores() {
    if (!isHttp) return;
    const scores = {};
    state.teams.forEach((t) => { scores[t.id] = t.score; });
    hostPost('/api/scores', { scores });
  }

  function buildBoardPayload() {
    const round = currentRound();
    return {
      title: content.title,
      roundName: round.name,
      roundSubtitle: round.subtitle || '',
      roundIndex: state.currentRound,
      roundCount: content.rounds.length,
      categories: (round.categories || []).map((cat) => ({
        title: cat.title,
        color: cat.color,
        cells: VALUES.map((value) => {
          const item = cat.questions[value] || { q: '' };
          const key = cellKey(round.id, cat.id, value);
          return {
            value,
            opened: state.opened.includes(key),
            empty: !hasQuestion(item),
          };
        }),
      })),
    };
  }

  function syncBoard() {
    if (!isHttp) return;
    hostPost('/api/board', { board: buildBoardPayload() });
  }

  function syncBreak(payload) {
    if (!isHttp) return;
    hostPost('/api/break', { break: payload || { active: false } });
  }

  /* ---------- Ключи и текущий раунд ---------- */
  const currentRound = () => content.rounds[state.currentRound] || content.rounds[0];
  const cellKey = (roundId, catId, value) => `${roundId}:${catId}:${value}`;

  function roundCells(round) {
    const list = [];
    (round.categories || []).forEach((cat) => {
      VALUES.forEach((value) => {
        const item = cat.questions[value];
        if (hasQuestion(item)) {
          list.push({ round, cat, value, item, key: cellKey(round.id, cat.id, value) });
        }
      });
    });
    return list;
  }

  const activeCells = (round) => roundCells(round);

  function isRoundComplete(round) {
    const cells = activeCells(round);
    return cells.length > 0 && cells.every((c) => state.opened.includes(c.key));
  }

  /* ---------- Игроки ---------- */
  function renderTeams() {
    scoreboard.innerHTML = '';
    state.teams.forEach((team, i) => {
      const card = document.createElement('div');
      card.className = 'team';
      card.style.setProperty('--team-color', TEAM_COLORS[i % TEAM_COLORS.length]);

      const color = document.createElement('span');
      color.className = 'team-color';

      const main = document.createElement('div');
      main.className = 'team-main';

      const input = document.createElement('input');
      input.className = 'team-name';
      input.value = team.name;
      input.setAttribute('aria-label', `Имя игрока ${i + 1}`);
      input.addEventListener('input', () => {
        const name = input.value.trim() || `Игрок ${i + 1}`;
        state.teams[i].name = name;
        if (content.participants[i] && content.participants[i].id === team.id) content.participants[i].name = name;
        saveAll();
        if (modal.classList.contains('open')) renderBuzzButtons();
      });

      const score = document.createElement('div');
      score.className = 'team-score';
      score.textContent = String(team.score);
      main.append(input, score);

      const controls = document.createElement('div');
      controls.className = 'team-controls';
      const plus = document.createElement('button');
      plus.type = 'button'; plus.textContent = '+'; plus.title = 'Добавить 100';
      plus.addEventListener('click', () => adjustTeam(i, 100));
      const minus = document.createElement('button');
      minus.type = 'button'; minus.textContent = '−'; minus.title = 'Снять 100';
      minus.addEventListener('click', () => adjustTeam(i, -100));
      controls.append(plus, minus);

      card.append(color, main, controls);
      scoreboard.append(card);
    });
  }

  function adjustTeam(index, delta) {
    if (!state.teams[index]) return;
    state.teams[index].score += delta;
    saveState();
    renderTeams();
    syncScores();
  }

  function syncTeamsWithParticipants() {
    const byId = new Map(state.teams.map((t) => [t.id, t]));
    state.teams = content.participants.map((p, i) => {
      const existing = byId.get(p.id);
      return {
        id: p.id,
        name: p.name,
        score: existing ? existing.score : 0,
      };
    });
    saveState();
    renderTeams();
  }

  /* ---------- Раунд и поле ---------- */
  function renderRoundBar() {
    const round = currentRound();
    roundLabel.textContent = `Раунд ${state.currentRound + 1} / ${content.rounds.length}`;
    roundName.textContent = round.name;
    roundSubtitle.textContent = round.subtitle || '';
    const cells = activeCells(round);
    const opened = cells.filter((c) => state.opened.includes(c.key)).length;
    roundProgress.textContent = `${opened} / ${cells.length}`;
    roundProgressBar.style.width = cells.length ? `${(opened / cells.length) * 100}%` : '0%';
  }

  function renderBoard() {
    const round = currentRound();
    board.innerHTML = '';
    const cats = round.categories || [];
    board.style.setProperty('--cols', String(Math.max(1, cats.length)));

    cats.forEach((cat) => {
      const head = document.createElement('div');
      head.className = 'cat-head';
      head.style.setProperty('--cat-color', cat.color);
      head.textContent = cat.title;
      board.append(head);
    });

    VALUES.forEach((value) => {
      cats.forEach((cat) => {
        const item = cat.questions[value] || { q: '' };
        const key = cellKey(round.id, cat.id, value);
        const isOpened = state.opened.includes(key);
        const isEmpty = !hasQuestion(item);
        const cell = document.createElement('button');
        cell.type = 'button';
        cell.className = 'cell';
        cell.style.setProperty('--cat-color', cat.color);
        cell.dataset.cat = cat.id;
        cell.dataset.value = String(value);
        if (isOpened || isEmpty) {
          cell.disabled = true;
          cell.textContent = '—';
          if (isEmpty) cell.classList.add('cell-empty');
        } else {
          cell.textContent = String(value);
          cell.addEventListener('click', () => openQuestion(round, cat, value));
        }
        board.append(cell);
      });
    });
  }

  function renderAll() {
    renderTeams();
    renderRoundBar();
    renderBoard();
    syncBoard();
  }

  /* ---------- Баззер: ручной выбор ведущим ---------- */
  function playBeep() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.16, ctx.currentTime + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.22);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.24);
      osc.addEventListener('ended', () => { try { ctx.close(); } catch (e) {} });
    } catch (e) { /* ignore */ }
  }

  function renderBuzzButtons() {
    if (!buzzTeams) return;
    buzzTeams.innerHTML = '';
    state.teams.forEach((team, i) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'buzz-btn';
      const isTried = triedPlayers.has(i);
      if (buzzIndex === i) btn.classList.add('winner');
      if (isTried) btn.classList.add('tried');
      btn.disabled = isTried || (buzzIndex !== null && buzzIndex !== i);
      btn.innerHTML = `<span>${escapeHtml(team.name)}${isTried ? ' · мимо' : ''}</span><span class="buzz-key">${i + 1}</span>`;
      btn.addEventListener('click', () => buzz(i));
      buzzTeams.append(btn);
    });
  }

  function resetBuzz() {
    buzzIndex = null;
    if (buzzResult) {
      buzzResult.hidden = true;
      buzzResult.textContent = '';
    }
    renderBuzzButtons();
  }

  function markCurrentOpened() {
    if (!currentQuestion) return;
    const { round, cat, value } = currentQuestion;
    const key = cellKey(round.id, cat.id, value);
    if (state.opened.includes(key)) return;
    state.opened.push(key);
    saveState();
    renderBoard();
    renderRoundBar();
    syncBoard();
  }

  function buzz(index, remote = false) {
    if (questionResolved || index < 0 || index >= state.teams.length || buzzIndex !== null || triedPlayers.has(index)) return;
    statusMessage = '';
    markCurrentOpened();
    buzzIndex = index;
    renderBuzzButtons();
    buzzResult.hidden = false;
    buzzResult.textContent = `Первым отвечает: ${state.teams[index].name}${remote ? ' · нажали на телефоне' : ''}`;
    playBeep();
    renderVerdict();
    if (!remote && isHttp && buzzRound) {
      hostPost('/api/buzz', { user: state.teams[index].id, round: buzzRound });
    }
  }

  function startBuzzSync(round) {
    stopBuzzSync();
    if (!isHttp) return;
    const poll = () => {
      fetch(`/api/state?round=${encodeURIComponent(round)}`, { headers: adminHeaderOnly() })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (!data || data.round !== buzzRound) return;
          if (data.winner && buzzIndex === null) {
            const idx = state.teams.findIndex((t) => t.id === data.winner);
            if (idx >= 0 && !triedPlayers.has(idx)) buzz(idx, true);
          }
        })
        .catch(() => {});
    };
    buzzTimer = setInterval(poll, 350);
    poll();
  }

  function stopBuzzSync() {
    if (buzzTimer) {
      clearInterval(buzzTimer);
      buzzTimer = null;
    }
  }

  function renderVerdict() {
    if (!verdict) return;
    if (!currentQuestion) {
      verdict.hidden = true;
      verdict.innerHTML = '';
      return;
    }
    const value = currentQuestion.value;
    if (questionResolved && buzzIndex !== null) {
      verdict.hidden = false;
      const team = state.teams[buzzIndex];
      verdict.innerHTML = `
        <div class="verdict-title">✅ ${escapeHtml(team.name)} ответил верно: +${value}</div>
        <div class="verdict-actions">
          <span class="verdict-hint">Правильный ответ показан игрокам. Закрой вопрос, когда все посмотрят.</span>
          <button type="button" class="btn btn-ghost" data-verdict="close">Закрыть вопрос</button>
        </div>`;
      return;
    }
    if (buzzIndex === null) {
      if (statusMessage) {
        verdict.hidden = false;
        verdict.innerHTML = `
          <div class="verdict-title">${escapeHtml(statusMessage)}</div>
          <div class="verdict-actions">
            <button type="button" class="btn btn-ghost" data-verdict="close">Закрыть без очков</button>
          </div>`;
      } else {
        verdict.hidden = true;
        verdict.innerHTML = '';
      }
      return;
    }
    verdict.hidden = false;
    const team = state.teams[buzzIndex];
    verdict.innerHTML = `
      <div class="verdict-title">${escapeHtml(team.name)} отвечает — <span>верно или нет?</span></div>
      <div class="verdict-actions">
        <button type="button" class="btn verdict-correct" data-verdict="correct">✅ Верно: +${value}</button>
        <button type="button" class="btn verdict-wrong" data-verdict="wrong">❌ Неверно: −${value}</button>
        <button type="button" class="btn btn-ghost" data-verdict="miss">Мимо (0)</button>
        <button type="button" class="btn btn-ghost" data-verdict="close">Закрыть без очков</button>
      </div>`;
  }

  /* ---------- Модалка вопроса ---------- */
  function openQuestion(round, cat, value) {
    const item = cat.questions[value];
    if (!hasQuestion(item)) return;
    currentQuestion = { round, cat, value, item };

    modalCat.textContent = `${round.name} · ${cat.title}`;
    modalCat.style.color = cat.color;
    modalValue.textContent = `${value}`;
    modalQuestion.textContent = item.q || '';
    modalQuestion.hidden = !String(item.q || '').trim();
    if (item.image) {
      modalImage.src = item.image;
      modalImageWrap.hidden = false;
    } else {
      modalImage.removeAttribute('src');
      modalImageWrap.hidden = true;
    }
    answerMain.textContent = item.a || '—';
    awardValue.textContent = String(value);
    modalAnswer.hidden = false;
    if (awardBox) awardBox.hidden = false;
    questionResolved = false;
    statusMessage = '';
    triedPlayers = new Set();

    resetBuzz();
    renderVerdict();
    buzzRound = `${round.id}:${cat.id}:${value}:${Date.now()}`;
    if (isHttp) {
      hostPost('/api/round', {
        round: buzzRound,
        label: `${cat.title} · ${value}`,
        question: { text: item.q, category: cat.title, value, image: item.image || '' },
      });
      syncScores();
      startBuzzSync(buzzRound);
    }

    awardTeams.innerHTML = '';
    state.teams.forEach((team, i) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'award-btn';
      btn.innerHTML = `${escapeHtml(team.name)} <small>+${value} → ${team.score + value}</small>`;
      btn.addEventListener('click', () => {
        markCurrentOpened();
        state.teams[i].score += value;
        saveState();
        renderTeams();
        syncScores();
        closeModal();
      });
      awardTeams.append(btn);
    });

    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
  }

  function closeModal() {
    if (!modal.classList.contains('open')) return;
    stopBuzzSync();
    if (isHttp && buzzRound) {
      hostPost('/api/round', { round: null });
    }
    buzzRound = null;
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    currentQuestion = null;
    // Если это был последний вопрос раунда — показать перерыв
    setTimeout(() => {
      if (breakScreen.hidden && !modal.classList.contains('open') && isRoundComplete(currentRound()) && !adminModal.classList.contains('open')) {
        showBreakScreen('roundComplete');
      }
    }, 60);
  }

  function escapeHtml(str) {
    return String(str).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  /* ---------- Экран перерыва / завершения раунда ---------- */
  function standingsHtml() {
    const sorted = [...state.teams].sort((a, b) => b.score - a.score);
    return sorted.map((t, i) => `
      <div class="break-row ${i === 0 && t.score > 0 ? 'lead' : ''}">
        <span class="break-place">${i + 1}</span>
        <span class="break-name">${escapeHtml(t.name)}</span>
        <span class="break-score">${t.score}</span>
      </div>
    `).join('');
  }

  function showBreakScreen(mode) {
    breakMode = mode;
    breakStandings.innerHTML = standingsHtml();
    if (mode === 'manual') {
      breakKicker.textContent = `Раунд ${state.currentRound + 1} · пауза`;
      breakTitle.textContent = 'Перерыв';
      breakText.textContent = 'Можно сходить в уборную, налить кофе и обсудить стратегию. Когда все готовы — продолжаем.';
      nextRoundBtn.textContent = 'Продолжить игру';
    } else {
      const round = currentRound();
      const isLast = state.currentRound >= content.rounds.length - 1;
      if (isLast) {
        breakKicker.textContent = 'Все раунды завершены';
        breakTitle.textContent = 'Финал!';
        breakText.textContent = 'Темы закончились — можно выдохнуть. Ниже итоговый счёт.';
        nextRoundBtn.textContent = 'Начать заново';
      } else {
        breakKicker.textContent = `${round.name} завершён`;
        breakTitle.textContent = 'Перерыв';
        breakText.textContent = 'Темы закончились — время сходить в уборную, налить кофе. Когда все готовы — жми кнопку.';
        nextRoundBtn.textContent = 'Следующий раунд →';
      }
    }
    breakScreen.hidden = false;
    syncScores();
    syncBreak({
      active: true,
      mode,
      kicker: breakKicker.textContent,
      title: breakTitle.textContent,
      text: breakText.textContent,
      isLast: mode === 'roundComplete' && state.currentRound >= content.rounds.length - 1,
    });
  }

  function hideBreakScreen() {
    const wasOpen = !breakScreen.hidden;
    breakScreen.hidden = true;
    breakMode = null;
    if (wasOpen) syncBreak(null);
  }

  nextRoundBtn.addEventListener('click', () => {
    if (breakMode === 'manual') {
      hideBreakScreen();
      return;
    }
    const isLast = state.currentRound >= content.rounds.length - 1;
    if (isLast) {
      state = defaultState();
      saveState();
      hideBreakScreen();
      renderAll();
      return;
    }
    state.currentRound += 1;
    saveState();
    hideBreakScreen();
    renderAll();
  });

  breakBtn.addEventListener('click', () => {
    if (modal.classList.contains('open')) closeModal();
    if (adminModal.classList.contains('open')) closeAdmin();
    showBreakScreen('manual');
  });

  resetBtn.addEventListener('click', () => {
    if (!confirm('Сбросить счёт, открытые вопросы и вернуться к раунду 1?')) return;
    closeModal();
    hideBreakScreen();
    state = defaultState();
    saveState();
    renderAll();
    syncScores();
  });

  /* ---------- Админка ---------- */
  function openAdmin() {
    if (modal.classList.contains('open')) closeModal();
    hideBreakScreen();
    adminRoundIndex = Math.max(0, Math.min(adminRoundIndex, content.rounds.length - 1));
    adminModal.classList.add('open');
    adminModal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    renderAdmin();
  }

  function closeAdmin() {
    if (!adminModal.classList.contains('open')) return;
    saveContentNow();
    adminModal.classList.remove('open');
    adminModal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    // Если раунд стал короче/длиннее — поправить текущий индекс
    if (state.currentRound >= content.rounds.length) {
      state.currentRound = content.rounds.length - 1;
      saveState();
    }
    renderAll();
    if (isRoundComplete(currentRound())) showBreakScreen('roundComplete');
  }

  function setAdminTab(tab) {
    document.querySelectorAll('.admin-tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    ['rounds', 'players', 'import'].forEach((t) => {
      const el = document.getElementById(`tab-${t}`);
      if (el) el.hidden = t !== tab;
    });
    if (tab === 'players') renderAdminPlayers();
  }

  function renderAdmin() {
    renderAdminRounds();
    renderAdminEditor();
    renderAdminPlayers();
  }

  function renderAdminRounds() {
    adminRounds.innerHTML = '';
    content.rounds.forEach((round, i) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'admin-round-btn' + (i === adminRoundIndex ? ' active' : '');
      btn.innerHTML = `<span>${escapeHtml(round.name)}</span><small>${round.categories.length} тем · ${activeCells(round).length} вопр.</small>`;
      btn.addEventListener('click', () => {
        adminRoundIndex = i;
        renderAdminRounds();
        renderAdminEditor();
      });
      adminRounds.append(btn);
    });
    const add = document.createElement('button');
    add.type = 'button';
    add.className = 'btn btn-ghost admin-add-round';
    add.id = 'addRoundBtn';
    add.textContent = '+ Новый раунд';
    add.addEventListener('click', () => {
      const n = content.rounds.length + 1;
      const round = makeBlankRound(`round-${Date.now()}`, `Раунд ${n}`);
      content.rounds.push(round);
      adminRoundIndex = content.rounds.length - 1;
      saveContentNow();
      renderAdmin();
      renderRoundBar();
    });
    adminRounds.append(add);
  }

  function makeBlankCategory() {
    return {
      id: `cat-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      title: 'Новая тема',
      color: TEAM_COLORS[Math.floor(Math.random() * TEAM_COLORS.length)],
      questions: normalizeQuestions({}),
    };
  }

  function makeBlankRound(id, name) {
    return {
      id,
      name,
      subtitle: 'Новый раунд',
      categories: Array.from({ length: 5 }, (_, i) => {
        const cat = makeBlankCategory();
        cat.title = `Тема ${i + 1}`;
        return cat;
      }),
    };
  }

  function renderAdminEditor() {
    const round = content.rounds[adminRoundIndex];
    if (!round) { adminEditor.innerHTML = ''; return; }

    adminEditor.innerHTML = `
      <div class="admin-editor-head">
        <div class="admin-field">
          <label>Название раунда</label>
          <input data-round-field="name" value="${escapeAttr(round.name)}">
        </div>
        <div class="admin-field">
          <label>Подзаголовок</label>
          <input data-round-field="subtitle" value="${escapeAttr(round.subtitle || '')}">
        </div>
        <div class="admin-editor-actions">
          <button class="btn btn-primary" type="button" data-action="set-current">Открыть этот раунд в игре</button>
          <button class="btn btn-ghost" type="button" data-action="dup-round">Дублировать раунд</button>
          <button class="btn btn-ghost danger" type="button" data-action="del-round">Удалить раунд</button>
        </div>
      </div>
      <div class="admin-cats">
        ${round.categories.map((cat, ci) => renderAdminCategory(cat, ci)).join('')}
      </div>
      <button class="btn btn-ghost admin-add-cat" type="button" data-action="add-cat">+ Добавить тему</button>
    `;
  }

  function renderAdminCategory(cat, ci) {
    const qs = VALUES.map((value) => renderAdminQuestion(cat, value)).join('');
    return `
      <details class="admin-cat" ${ci === 0 ? 'open' : ''}>
        <summary>
          <span class="cat-dot" style="background:${escapeAttr(cat.color)}"></span>
          <span class="cat-sum-title" data-sum-title="${escapeAttr(cat.id)}">${escapeHtml(cat.title)}</span>
        </summary>
        <div class="admin-cat-body">
          <div class="admin-cat-row">
            <label>Название темы
              <input data-cat-id="${escapeAttr(cat.id)}" data-cat-field="title" value="${escapeAttr(cat.title)}">
            </label>
            <label class="color-field">Цвет
              <input type="color" data-cat-id="${escapeAttr(cat.id)}" data-cat-field="color" value="${escapeAttr(cat.color)}">
            </label>
            <button class="btn btn-ghost danger" type="button" data-action="del-cat" data-cat-id="${escapeAttr(cat.id)}">Удалить тему</button>
          </div>
          <div class="admin-questions">${qs}</div>
        </div>
      </details>
    `;
  }

  function renderAdminQuestion(cat, value) {
    const item = cat.questions[value] || { q: '', a: '', image: '' };
    const preview = item.image
      ? `<img src="${escapeAttr(item.image)}" alt="">`
      : '<span>нет картинки</span>';
    return `
      <div class="admin-q">
        <div class="admin-q-value">${value}</div>
        <label>Вопрос
          <textarea rows="2" placeholder="Можно оставить пустым, если есть картинка" data-cat-id="${escapeAttr(cat.id)}" data-value="${value}" data-q-field="q">${escapeHtml(item.q)}</textarea>
        </label>
        <label>Ответ
          <textarea rows="2" data-cat-id="${escapeAttr(cat.id)}" data-value="${value}" data-q-field="a">${escapeHtml(item.a)}</textarea>
        </label>
        <div class="admin-q-image">
          <div class="admin-image-label">Картинка к вопросу</div>
          <div class="admin-image-controls">
            <input type="file" accept="image/*" data-image-upload data-cat-id="${escapeAttr(cat.id)}" data-value="${value}">
            <button type="button" class="btn btn-ghost danger" data-action="del-image" data-cat-id="${escapeAttr(cat.id)}" data-value="${value}">Убрать картинку</button>
          </div>
          <div class="admin-image-preview" data-image-preview>${preview}</div>
        </div>
      </div>
    `;
  }

  function resizeImageFile(file) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      const objUrl = URL.createObjectURL(file);
      img.onload = () => {
        try {
          const maxSide = 1200;
          const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
          const w = Math.max(1, Math.round(img.width * scale));
          const h = Math.max(1, Math.round(img.height * scale));
          const canvas = document.createElement('canvas');
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#0a0d0c';
          ctx.fillRect(0, 0, w, h);
          ctx.drawImage(img, 0, 0, w, h);
          URL.revokeObjectURL(objUrl);
          resolve(canvas.toDataURL('image/jpeg', 0.82));
        } catch (err) {
          URL.revokeObjectURL(objUrl);
          reject(err);
        }
      };
      img.onerror = () => { URL.revokeObjectURL(objUrl); reject(new Error('не удалось прочитать изображение')); };
      img.src = objUrl;
    });
  }

  function updateAdminImagePreview(catId, value, url) {
    const input = adminEditor.querySelector(`[data-image-upload][data-cat-id="${cssEscape(catId)}"][data-value="${value}"]`);
    const q = input && input.closest('.admin-q');
    const box = q && q.querySelector('[data-image-preview]');
    if (box) box.innerHTML = url ? `<img src="${escapeAttr(url)}" alt="">` : '<span>нет картинки</span>';
  }

  function escapeAttr(str) {
    return String(str).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function findCat(catId) {
    const round = content.rounds[adminRoundIndex];
    return round ? round.categories.find((c) => c.id === catId) : null;
  }

  adminEditor.addEventListener('input', (e) => {
    const t = e.target;
    const round = content.rounds[adminRoundIndex];
    if (!round) return;
    if (t.dataset.roundField) {
      round[t.dataset.roundField] = t.value;
      saveContentDebounced();
      renderAdminRounds();
      renderRoundBar();
      return;
    }
    if (t.dataset.catId && t.dataset.catField) {
      const cat = findCat(t.dataset.catId);
      if (!cat) return;
      cat[t.dataset.catField] = t.value;
      if (t.dataset.catField === 'title') {
        const sum = adminEditor.querySelector(`[data-sum-title="${cssEscape(cat.id)}"]`);
        if (sum) sum.textContent = t.value || 'Без названия';
      }
      if (t.dataset.catField === 'color') {
        const summary = t.closest('.admin-cat') && t.closest('.admin-cat').querySelector('.cat-dot');
        if (summary) summary.style.background = t.value;
      }
      saveContentDebounced();
      return;
    }
    if (t.dataset.catId && t.dataset.value && t.dataset.qField) {
      const cat = findCat(t.dataset.catId);
      if (!cat) return;
      const item = cat.questions[t.dataset.value];
      if (!item) return;
      item[t.dataset.qField] = t.value;
      saveContentDebounced();
    }
  });

  adminEditor.addEventListener('change', async (e) => {
    const input = e.target.closest('[data-image-upload]');
    if (!input || !input.files || !input.files[0]) return;
    const catId = input.dataset.catId;
    const val = input.dataset.value;
    const cat = findCat(catId);
    if (!cat) return;
    const item = cat.questions[val];
    if (!item) return;
    try {
      input.disabled = true;
      const dataUrl = await resizeImageFile(input.files[0]);
      let url = dataUrl;
      if (isHttp) {
        const r = await fetch('/api/upload-image', {
          method: 'POST',
          headers: adminHeaders(),
          body: JSON.stringify({ data: dataUrl }),
        });
        if (!r.ok) throw new Error(`сервер ответил ${r.status}`);
        const data = await r.json();
        url = data.url;
      }
      item.image = url;
      saveContentNow();
      updateAdminImagePreview(catId, val, url);
    } catch (err) {
      alert('Не удалось загрузить картинку: ' + err.message);
    } finally {
      input.disabled = false;
      input.value = '';
    }
  });

  adminEditor.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-action]');
    if (!btn) return;
    const round = content.rounds[adminRoundIndex];
    if (!round) return;
    const action = btn.dataset.action;
    if (action === 'del-image') {
      const cat = findCat(btn.dataset.catId);
      if (!cat) return;
      const val = btn.dataset.value;
      const item = cat.questions[val];
      if (!item) return;
      item.image = '';
      saveContentNow();
      updateAdminImagePreview(btn.dataset.catId, val, '');
      return;
    }
    if (action === 'add-cat') {
      round.categories.push(makeBlankCategory());
      saveContentNow();
      renderAdminEditor();
      renderAdminRounds();
      return;
    }
    if (action === 'del-cat') {
      const catId = btn.dataset.catId;
      if (round.categories.length <= 1) { alert('В раунде должна остаться хотя бы одна тема'); return; }
      if (!confirm('Удалить тему вместе с вопросами?')) return;
      round.categories = round.categories.filter((c) => c.id !== catId);
      saveContentNow();
      renderAdminEditor();
      renderAdminRounds();
      return;
    }
    if (action === 'set-current') {
      state.currentRound = adminRoundIndex;
      saveState();
      closeAdmin();
      return;
    }
    if (action === 'dup-round') {
      const copy = clone(round);
      copy.id = `round-${Date.now()}`;
      copy.name = `${round.name} (копия)`;
      copy.categories.forEach((c) => { c.id = `cat-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`; });
      content.rounds.splice(adminRoundIndex + 1, 0, copy);
      adminRoundIndex += 1;
      saveContentNow();
      renderAdmin();
      renderRoundBar();
      return;
    }
    if (action === 'del-round') {
      if (content.rounds.length <= 1) { alert('Должен остаться хотя бы один раунд'); return; }
      if (!confirm(`Удалить раунд «${round.name}»?`)) return;
      content.rounds.splice(adminRoundIndex, 1);
      adminRoundIndex = Math.max(0, Math.min(adminRoundIndex, content.rounds.length - 1));
      if (state.currentRound >= content.rounds.length) state.currentRound = content.rounds.length - 1;
      saveAll();
      renderAdmin();
      renderRoundBar();
      renderBoard();
    }
  });

  function cssEscape(str) {
    if (window.CSS && window.CSS.escape) return window.CSS.escape(str);
    return String(str).replace(/["\\]/g, '\\$&');
  }

  function renderAdminPlayers() {
    if (!adminPlayers) return;
    adminPlayers.innerHTML = '';
    content.participants.forEach((p, i) => {
      const row = document.createElement('label');
      row.className = 'admin-player-row';
      const num = document.createElement('span');
      num.className = 'admin-player-num';
      num.textContent = String(i + 1);
      const input = document.createElement('input');
      input.value = p.name;
      input.addEventListener('input', () => {
        const name = input.value.trim() || `Игрок ${i + 1}`;
        p.name = name;
        const team = state.teams.find((t) => t.id === p.id);
        if (team) team.name = name;
        saveAll();
        renderTeams();
        if (modal.classList.contains('open')) renderBuzzButtons();
      });
      row.append(num, input);
      adminPlayers.append(row);
    });
  }

  /* ---------- Импорт / экспорт ---------- */
  function adminMessage(text) {
    if (!adminMsg) return;
    adminMsg.hidden = false;
    adminMsg.textContent = text;
  }

  exportBtn.addEventListener('click', () => {
    const blob = new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'svoya-igra-voprosy.json';
    document.body.append(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    adminMessage('JSON скачан');
  });

  importFile.addEventListener('change', () => {
    const file = importFile.files && importFile.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result));
        content = normalizeContent(parsed);
        if (state.currentRound >= content.rounds.length) state.currentRound = 0;
        content.participants.forEach((p, i) => {
          const team = state.teams.find((t) => t.id === p.id) || state.teams[i];
          if (team) { team.id = p.id; team.name = p.name; }
        });
        saveAll();
        adminRoundIndex = 0;
        renderAdmin();
        renderAll();
        adminMessage('Вопросы загружены');
      } catch (err) {
        adminMessage('Не получилось загрузить JSON: ' + err.message);
      }
      importFile.value = '';
    };
    reader.readAsText(file);
  });

  resetContentBtn.addEventListener('click', () => {
    if (!confirm('Сбросить все вопросы и раунды к стандартным? Ваши изменения в админке пропадут.')) return;
    content = normalizeContent(clone(QUIZ_DEFAULT));
    // сохранить очки по id, если игроки совпали
    syncTeamsWithParticipants();
    if (state.currentRound >= content.rounds.length) state.currentRound = 0;
    saveAll();
    adminRoundIndex = 0;
    renderAdmin();
    renderAll();
    adminMessage('Вопросы сброшены к стандартным');
  });

  /* ---------- Слушатели ---------- */
  if (verdict) {
    verdict.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-verdict]');
      if (!btn || !currentQuestion) return;
      const action = btn.dataset.verdict;
      if (action === 'close') { closeModal(); return; }
      if (buzzIndex === null) return;
      const idx = buzzIndex;
      const value = currentQuestion.value;
      const team = state.teams[idx];
      if (action === 'correct') {
        team.score += value;
        saveState();
        renderTeams();
        syncScores();
        questionResolved = true;
        statusMessage = '';
        if (awardBox) awardBox.hidden = true;
        if (isHttp && buzzRound && currentQuestion) {
          const it = currentQuestion.item;
          hostPost('/api/reveal', {
            round: buzzRound,
            revealed: true,
            answer: { text: it.a || '', fact: it.fact || '', meme: it.meme || '' },
          });
        }
        renderVerdict();
        return;
      }
      // Неверно или мимо: штраф (или без), ход переходит к следующему игроку
      if (action === 'wrong') team.score -= value;
      triedPlayers.add(idx);
      saveState();
      renderTeams();
      syncScores();
      const penalty = action === 'wrong' ? `−${value}` : 'без штрафа';
      if (isHttp && buzzRound) {
        hostPost('/api/block', { user: team.id, round: buzzRound });
        hostPost('/api/reopen', { round: buzzRound });
        hostPost('/api/reveal', { round: buzzRound, revealed: false });
      }
      if (triedPlayers.size >= state.teams.length) {
        statusMessage = `Все игроки ответили неверно. ${team.name}: ${penalty}. Закрой вопрос без очков.`;
      } else {
        statusMessage = `${team.name}: неверно (${penalty}). Ждём следующего игрока…`;
      }
      resetBuzz();
      renderVerdict();
    });
  }
  document.getElementById('modalClose').addEventListener('click', closeModal);
  modal.addEventListener('click', (e) => { if (e.target.dataset.close) closeModal(); });
  adminBtn.addEventListener('click', openAdmin);
  adminClose.addEventListener('click', closeAdmin);
  adminModal.addEventListener('click', (e) => { if (e.target.dataset.adminClose) closeAdmin(); });
  document.querySelectorAll('.admin-tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => setAdminTab(btn.dataset.tab));
  });

  document.addEventListener('keydown', (e) => {
    if (adminModal.classList.contains('open')) {
      if (e.key === 'Escape') closeAdmin();
      return;
    }
    if (breakScreen.hidden === false) {
      if (e.key === 'Escape' && breakMode === 'manual') hideBreakScreen();
      return;
    }
    if (e.key === 'Escape') {
      if (modal.classList.contains('open')) closeModal();
      return;
    }
    if (!modal.classList.contains('open')) return;
    if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (/^[1-7]$/.test(e.key) && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      buzz(Number(e.key) - 1);
      return;
    }
  });

  /* ---------- Старт ---------- */
  if (linksBtn && isHttp) linksBtn.hidden = false;
  ensureAdminKey().then(() => {
    renderAll();
    if (isRoundComplete(currentRound())) showBreakScreen('roundComplete');
    if (isHttp) {
      setInterval(() => { syncBoard(); syncScores(); }, 5000);
    }
  });
})();
