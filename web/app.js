/* Jiro(가칭) 설문 응답 분석 화면.
   왼쪽에서 질문하면 /api/ask 를 호출하고, 답변과 출처를 보여준다.
   이어서 묻기를 위해 앞의 질문과 해석을 함께 보낸다. 대화는 서버에 저장하지 않는다. */
(function () {
  'use strict';

  var app = document.getElementById('app');
  var chat = document.getElementById('chat');
  var scroll = document.getElementById('scroll');
  var form = document.getElementById('form');
  var input = document.getElementById('ask');
  var sendBtn = document.getElementById('send');
  var panelBody = document.getElementById('panelBody');
  var tabMatches = document.getElementById('tabMatches');
  var tabSurvey = document.getElementById('tabSurvey');
  var tabCount = document.getElementById('tabCount');

  var survey = null;      // 설문 정보
  var turns = [];         // 이번 대화의 질문과 결과
  var shown = null;       // 패널에 보이는 결과
  var busy = false;

  var EXAMPLES = [
    '배송이 느리다고 한 사람이 얼마나 돼?',
    '30대 직장인 중에 환불이 불편하다고 한 사람이 몇 명이고 뭐라고 했어?',
    '멤버십 가입자 중에 쿠폰이나 혜택이 아쉽다고 한 사람은?'
  ];

  // ---------- 작은 도구
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function num(n) { return Number(n).toLocaleString('ko-KR'); }
  function svg(paths, cls) {
    var ns = 'http://www.w3.org/2000/svg';
    var s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('aria-hidden', 'true');
    s.setAttribute('class', cls || 'i');
    paths.forEach(function (d) {
      var p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      s.appendChild(p);
    });
    return s;
  }
  function toBottom() { scroll.scrollTop = scroll.scrollHeight; }
  function profileText(p) {
    return [p[0], p[1], p[2], p[3] ? '이용 ' + p[3] : ''].filter(Boolean).join(' · ');
  }

  // ---------- 첫 화면
  function renderHello() {
    chat.replaceChildren();
    var box = el('div', 'x-hello');
    box.appendChild(el('div', 'x-ttl', '응답에서 무엇을 찾아볼까요?'));
    var lead = survey && survey.ready
      ? '응답자 ' + num(survey.respondents) + '명의 주관식 답에서 찾아, 인원수와 원문을 출처와 함께 보여드려요.'
      : '설문 데이터를 아직 불러오지 못했어요.';
    box.appendChild(el('div', 't3', lead));
    chat.appendChild(box);
    var list = el('div', 'x-egs');
    list.style.padding = '0 3px';
    EXAMPLES.forEach(function (q) {
      var b = el('button', null);
      b.type = 'button';
      b.appendChild(svg(['M5 12h14', 'M13 6l6 6-6 6'], 'i s'));
      b.appendChild(el('span', null, q));
      b.addEventListener('click', function () {   // 입력 칸에 넣기만 하고, 보내는 것은 사용자가 한다
        input.value = q;
        syncInput();
        input.focus();
      });
      list.appendChild(b);
    });
    chat.appendChild(list);
  }

  // ---------- 설문 정보
  function loadSurvey() {
    fetch('/api/survey', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        survey = data;
        document.getElementById('surveyTitle').textContent = data.ready ? data.title : '설문 데이터 없음';
        document.getElementById('sideSurvey').textContent = data.ready ? data.title : '설문 데이터 없음';
        if (!turns.length) renderHello();
        if (!shown) renderSurveyPanel();
      })
      .catch(function () {
        document.getElementById('surveyTitle').textContent = '설문 정보를 불러오지 못했어요';
        document.getElementById('sideSurvey').textContent = '설문 정보를 불러오지 못했어요';
        renderHello();
      });
  }

  function kpi(label, value) {
    var k = el('div', 'kpi');
    k.appendChild(el('span', 'lbl', label));
    k.appendChild(el('span', 'big num', value));
    return k;
  }

  function renderSurveyPanel() {
    setTab('survey');
    panelBody.replaceChildren();
    if (!survey || !survey.ready) {
      var e = el('div', 'x-empty');
      e.appendChild(el('span', null, '아직 적재된 설문 데이터가 없어요.'));
      e.appendChild(el('span', 'cap', '설문 파일을 올리면 자동으로 적재돼요.'));
      panelBody.appendChild(e);
      return;
    }
    var grid = el('div', 'x-kpis');
    grid.appendChild(kpi('분석한 응답', num(survey.respondents) + '명'));
    grid.appendChild(kpi('문항', '객관식 ' + survey.objective_count + ' · 주관식 ' + survey.subjective.length));
    grid.appendChild(kpi('응답 조각', num(survey.chunks) + '개'));
    panelBody.appendChild(grid);
    panelBody.appendChild(el('div', 'x-sect', '찾아보는 주관식 문항'));
    var card = el('div', 'ins');
    survey.subjective.forEach(function (q) {
      var row = el('div', 'x-qrow');
      row.appendChild(el('span', 'x-no num', '문항 ' + q.no));
      row.appendChild(el('span', 'g1', q.text));
      card.appendChild(row);
    });
    panelBody.appendChild(card);
    panelBody.appendChild(el('div', 'x-sect', '조건으로 쓸 수 있는 범주'));
    var card2 = el('div', 'ins');
    survey.profile.forEach(function (p) {
      var row = el('div', 'x-qrow');
      row.appendChild(el('span', 'x-no', p.text));
      row.appendChild(el('span', 'g1 t2', p.options.join(' · ')));
      card2.appendChild(row);
    });
    panelBody.appendChild(card2);
    panelBody.appendChild(el('div', 'cap t3', survey.note));
  }

  // ---------- 해당 응답 패널
  function setTab(name) {
    var isMatches = name === 'matches';
    tabMatches.classList.toggle('on', isMatches);
    tabSurvey.classList.toggle('on', !isMatches);
    tabMatches.setAttribute('aria-selected', String(isMatches));
    tabSurvey.setAttribute('aria-selected', String(!isMatches));
  }

  function renderMatches(result, focusKey) {
    shown = result;
    setTab('matches');
    tabCount.textContent = result && result.found ? String(result.count) : '';
    panelBody.replaceChildren();
    if (!result) {
      var e0 = el('div', 'x-empty');
      e0.appendChild(el('span', null, '질문하면 해당하는 응답이 여기에 모여요.'));
      panelBody.appendChild(e0);
      return;
    }
    var scope = result.scope;
    var grid = el('div', 'x-kpis');
    grid.appendChild(kpi('대상 인원', num(scope.respondents) + '명'));
    grid.appendChild(kpi('해당 인원', num(result.count || 0) + '명'));
    grid.appendChild(kpi('확인한 조각', num(scope.checked || 0) + '개'));
    panelBody.appendChild(grid);
    panelBody.appendChild(el('div', 'cap t3', scopeText(result)));

    if (!result.found) {
      var e = el('div', 'x-empty');
      e.appendChild(el('span', null, '해당하는 응답을 찾지 못했어요.'));
      e.appendChild(el('span', 'cap', '조건이나 표현을 바꿔 다시 물어보세요.'));
      panelBody.appendChild(e);
      return;
    }
    var cited = {};
    result.sources.forEach(function (s) { cited[s.key] = s.n; });
    var label = '해당 응답 ' + num(result.match_chunks) + '건';
    if (result.matches.length < result.match_chunks) label += ' 중 ' + num(result.matches.length) + '건 표시';
    panelBody.appendChild(el('div', 'x-sect', label));
    var target = null;
    result.matches.forEach(function (m) {
      var card = el('div', 'ins');
      card.dataset.key = m.key;
      var txt = el('div', 'x-txt');
      if (cited[m.key]) txt.appendChild(el('span', 'cite on', String(cited[m.key])));
      txt.appendChild(document.createTextNode(m.chunk_text));
      card.appendChild(txt);
      if (m.answer_text !== m.chunk_text) {
        var q = el('div', 'quote');
        q.appendChild(el('span', 'cap t3', '원래 답 전체'));
        q.appendChild(el('span', null, m.answer_text));
        card.appendChild(q);
      }
      card.appendChild(el('div', 'cap num', '문항 ' + m.question_no + ' · ' + m.question_short + ' · ' + profileText(m.profile) + ' · ' + m.respondent_id));
      panelBody.appendChild(card);
      if (m.key === focusKey) target = card;
    });
    if (target) {
      target.classList.add('x-hl');
      target.scrollIntoView({ block: 'center' });
    } else {
      panelBody.scrollTop = 0;
    }
  }

  function scopeText(result) {
    var s = result.scope;
    var qs = s.questions.length === (survey ? survey.subjective.length : 5)
      ? '주관식 ' + s.questions.length + '개 문항'
      : s.questions.map(function (q) { return '문항 ' + q.no; }).join(', ');
    var base = '확인한 범위: ' + s.target + '가 ' + qs + '에 쓴 응답 조각 ' + num(s.chunks) + '개';
    if (!s.chunks) return base + '. 조건에 맞는 응답이 없어요.';
    if (s.all_checked) return base + ' 전부.';
    var why = s.stop_reason === '시간 한도' ? ' (시간 한도로 여기까지 확인)' : '';
    return base + ' 중 질문과 뜻이 가까운 ' + num(s.checked) + '개' + why + '.';
  }

  // ---------- 대화
  function addUser(text) {
    chat.appendChild(el('div', 'ub', text));
  }

  function addPending() {
    var wrap = el('div', 'in');
    var work = el('div', 'x-work');
    work.setAttribute('role', 'status');
    work.appendChild(svg(['M12 4a8 8 0 0 1 8 8'], 'i x-spinner'));
    work.appendChild(el('span', null, '찾는 중'));
    work.appendChild(el('span', 'ob', '응답 조각을 가까운 순서로 확인하고 있어요'));
    wrap.appendChild(work);
    var sks = el('div', 'x-sks');
    sks.setAttribute('aria-hidden', 'true');
    ['72%', '48%'].forEach(function (w) {
      var s = el('span', 'sk');
      s.style.width = w;
      sks.appendChild(s);
    });
    wrap.appendChild(sks);
    chat.appendChild(wrap);
    toBottom();
    return wrap;
  }

  function answerParagraph(result) {
    // 답변 문장의 [1], [2]를 눌러서 원문을 볼 수 있는 출처 번호로 바꾼다.
    var p = el('p');
    var byN = {};
    (result.sources || []).forEach(function (s) { byN[s.n] = s; });
    result.answer.split(/(\[\d+\])/).forEach(function (part) {
      var m = /^\[(\d+)\]$/.exec(part);
      if (m && byN[m[1]]) {
        var a = el('a', 'cite', m[1]);
        a.href = '#';
        a.setAttribute('aria-label', '출처 ' + m[1] + ' 원문 보기');
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          renderMatches(result, byN[m[1]].key);
          app.classList.add('panel-open');
        });
        p.appendChild(a);
      } else if (part) {
        p.appendChild(document.createTextNode(part));
      }
    });
    return p;
  }

  function addAnswer(result) {
    var s = result.scope;
    if (s.checked) {
      var line = el('div', 'in');
      var cl = el('div', 'cl');
      cl.appendChild(el('span', null, '읽음'));
      cl.appendChild(el('span', 'ob', '응답 조각 ' + num(s.checked) + '개'));
      line.appendChild(cl);
      chat.appendChild(line);
    }
    var body = el('div', 'in md');
    body.appendChild(answerParagraph(result));
    chat.appendChild(body);

    if (result.kind === 'guide') return;
    var meta = el('div', 'in');
    if (s.conditions.length) {
      var row = el('div', 'x-meta');
      row.appendChild(el('span', 'cap t3', '적용한 조건'));
      s.conditions.forEach(function (c) {
        row.appendChild(el('span', 'badge sq blu', c.label + ' ' + c.values.join('·')));
      });
      meta.appendChild(row);
    }
    meta.appendChild(el('span', 'cap x-scope', scopeText(result)));
    if (result.found) {
      var open = el('button', 'x-linkbtn', '해당 응답 ' + num(result.count) + '명 원문 보기');
      open.type = 'button';
      open.style.alignSelf = 'flex-start';
      open.addEventListener('click', function () {
        renderMatches(result);
        app.classList.add('panel-open');
      });
      meta.appendChild(open);
    }
    chat.appendChild(meta);
  }

  function addError(message, retry) {
    var wrap = el('div', 'in');
    var note = el('div', 'note red');
    note.setAttribute('role', 'alert');
    note.appendChild(el('span', 'g1', message));
    var again = el('button', 'nlk', '다시 시도');
    again.type = 'button';
    again.addEventListener('click', function () {
      wrap.remove();
      retry();
    });
    note.appendChild(again);
    wrap.appendChild(note);
    chat.appendChild(wrap);
    toBottom();
  }

  function request(question) {
    busy = true;
    syncInput();
    var pending = addPending();
    // 이어서 묻기: 앞의 질문과 그 해석을 함께 보낸다.
    var history = turns.map(function (t) { return { question: t.question, interpretation: t.interpretation }; });
    fetch('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: question, history: history })
    })
      .then(function (r) {
        return r.json().then(function (data) { return { ok: r.ok, status: r.status, data: data }; });
      })
      .then(function (res) {
        pending.remove();
        if (!res.ok) {
          var msg = res.status === 504 ? '시간이 오래 걸려 답을 받지 못했어요' : (res.data.message || '답을 받지 못했어요');
          addError(msg, function () { request(question); });
          return;
        }
        var result = res.data;
        if (result.kind !== 'guide') turns.push(result);
        addAnswer(result);
        if (result.kind !== 'guide') renderMatches(result);
        toBottom();
      })
      .catch(function () {
        pending.remove();
        addError('답을 받지 못했어요 · 연결을 확인해 주세요', function () { request(question); });
      })
      .then(function () {
        busy = false;
        syncInput();
        input.focus();
      });
  }

  function submit() {
    var question = input.value.trim();
    if (!question || busy) return;
    if (!turns.length && chat.querySelector('.x-hello')) chat.replaceChildren();
    addUser(question);
    input.value = '';
    syncInput();
    request(question);
  }

  function syncInput() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 132) + 'px';
    var off = busy || !input.value.trim();
    sendBtn.disabled = off;
    sendBtn.classList.toggle('off', off);
  }

  // ---------- 연결
  form.addEventListener('submit', function (ev) { ev.preventDefault(); submit(); });
  input.addEventListener('input', syncInput);
  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      submit();
    }
  });
  document.getElementById('newChat').addEventListener('click', function () {
    if (busy) return;
    turns = [];
    shown = null;
    tabCount.textContent = '';
    renderHello();
    renderSurveyPanel();
  });
  tabMatches.addEventListener('click', function () { renderMatches(turns.length ? (shown || turns[turns.length - 1]) : null); });
  tabSurvey.addEventListener('click', function () { var keep = shown; renderSurveyPanel(); shown = keep; });
  function setSide(open) {
    app.classList.toggle('side-open', open);
    document.getElementById('openSide').setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  document.getElementById('openSide').addEventListener('click', function () { setSide(true); });
  document.getElementById('closeSide').addEventListener('click', function () { setSide(false); });
  document.getElementById('sideScrim').addEventListener('click', function () { setSide(false); });
  document.getElementById('sideNew').addEventListener('click', function () {
    document.getElementById('newChat').click();
    if (window.matchMedia('(max-width: 1180px)').matches) setSide(false);
  });
  document.getElementById('openPanel').addEventListener('click', function () { app.classList.add('panel-open'); });
  document.getElementById('closePanel').addEventListener('click', function () { app.classList.remove('panel-open'); });

  renderHello();
  renderSurveyPanel();
  loadSurvey();
})();
