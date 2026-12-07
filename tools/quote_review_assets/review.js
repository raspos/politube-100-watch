'use strict';

const $ = selector => document.querySelector(selector);
const form = $('#form');
const fields = [...form.elements].filter(element => element.name);
const status = $('#status');
const actionButtons = [...document.querySelectorAll('[data-action]')];
const actionNames = {approve:'승인', archive_only:'제외', hold:'보류'};
const edits = new Map();
let state;
let selected;
let item;
let busy = false;
let exactSelection = '';

async function api(path, data) {
  const options = data === undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data),
  };
  const response = await fetch('api/' + path, {...options, cache:'no-store'});
  const result = await response.json();
  if (!response.ok) throw Error(result.error || '검수 요청에 실패했습니다.');
  return result;
}

function message(text, error = false) {
  status.textContent = text;
  status.dataset.error = String(error);
}

function visibleQueue() {
  const filter = $('#queue-filter').value;
  return state.queue.filter(row => filter === 'all' || filter === (row.action || 'unreviewed'));
}

function makeOption(value, label) {
  const option = document.createElement('option');
  option.value = value;
  option.textContent = label;
  return option;
}

function renderQueue() {
  const visible = visibleQueue();
  const rows = visible.map(row => {
    const button = document.createElement('button');
    const title = document.createElement('strong');
    const meta = document.createElement('small');
    title.textContent = row.title;
    meta.textContent = [row.priority ? '검토 순서 ' + row.priority : '', row.outlet, row.published_at.slice(0, 10),
      actionNames[row.action] || '미검토', row.editorial_hold ? '편집 검토 필요' : '',
      row.packet_exists ? '' : '원문 준비 대기'].filter(Boolean).join(' · ');
    button.type = 'button';
    button.setAttribute('aria-current', String(row.key === selected));
    button.append(title, meta);
    button.addEventListener('click', () => openItem(row.key, {focus:true}));
    return button;
  });
  $('#queue').replaceChildren(...rows);
  $('#export').disabled = busy || !state.queue.some(row => ['approve','archive_only'].includes(row.action));
  const index = visible.findIndex(row => row.key === selected);
  $('#previous').disabled = busy || index <= 0;
  $('#next').disabled = busy || index < 0 || index >= visible.length - 1;
  for (const button of actionButtons) {
    button.disabled = busy || !item || button.dataset.action !== 'hold' && !item.ready;
  }
}

function modelSummary(item, provider) {
  const model = item.model_results[provider];
  if (!model || typeof model !== 'object') return '보류 등록 시 통과 · 원응답 미기록';
  const channel = state.channels.find(row => row.channel_id === model.channel_id);
  return [model.decision || '기록 있음', model.speaker_name, model.speaker_role, channel?.channel_name].filter(Boolean).join(' · ');
}

function formatStamp(value) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('ko-KR', {
    timeZone:'Asia/Seoul', dateStyle:'medium', timeStyle:'short',
  }).format(date) : '보도일 미확인';
}

function renderItem() {
  $('#empty').hidden = Boolean(item);
  $('#item').hidden = !item;
  if (!item) {
    $('#empty-message').textContent = state.queue.length ? '선택한 필터의 후보가 없습니다.' : '현재 검수 대기 후보가 없습니다.';
    renderQueue();
    return;
  }
  exactSelection = '';
  $('#item-title').textContent = item.title;
  $('#item-meta').textContent = [item.outlet, formatStamp(item.published_at) + ' KST', item.lane === 'historical' ? '과거 백필' : '일별 수집', item.draft?.action && actionNames[item.draft.action]].filter(Boolean).join(' · ');
  $('#source').href = item.source_url;
  $('#literal').textContent = item.literal ? '“' + item.literal + '”' : '원문 일치 확인 대기';
  $('#missing-source').hidden = item.ready;
  $('#proof').hidden = !item.ready;
  $('#gemini').textContent = modelSummary(item, 'gemini');
  $('#openai').textContent = modelSummary(item, 'openai');
  $('#disagreement').textContent = item.disagreement_reason || '공개 기준에 따라 검토 대기 · 추가 사유 미기록';
  $('#channel-hints').textContent = item.candidate_channels.length ? '수집 검색 후보 · ' + item.candidate_channels.join(' / ') : '';
  const contextSelector = $('#occurrence');
  contextSelector.replaceChildren(...item.contexts.map((_, index) => makeOption(String(index), '인용 위치 ' + (index + 1))));
  contextSelector.hidden = item.contexts.length <= 1;
  $('#source-context').textContent = item.contexts[0] || '';
  const values = {...item.proposal, ...item.draft, ...edits.get(item.key)};
  for (const field of fields) {
    if (field.type === 'checkbox') field.checked = values[field.name] === true;
    else field.value = values[field.name] || '';
  }
  renderQueue();
}

async function openItem(key, {focus = false} = {}) {
  if (busy || !key) return;
  busy = true;
  selected = key;
  item = null;
  renderQueue();
  try {
    item = await api('item/' + key);
    renderItem();
    if (focus) {
      const heading = $('#item-title');
      heading.tabIndex = -1;
      heading.focus({preventScroll:true});
    }
  } catch (error) {
    message(error.message, true);
    renderItem();
  } finally {
    busy = false;
    renderQueue();
  }
}

function move(by) {
  const queue = visibleQueue();
  const index = queue.findIndex(row => row.key === selected);
  const next = queue[index + by];
  if (index >= 0 && next) openItem(next.key, {focus:true});
}

function valuesFromForm() {
  return Object.fromEntries(fields.map(element => [element.name, element.type === 'checkbox' ? element.checked : element.value]));
}

async function decide(action) {
  if (busy || !item || action !== 'hold' && !item.ready) return;
  busy = true;
  renderQueue();
  try {
    const values = valuesFromForm();
    const result = await api('decision', {...values, key:item.key, action});
    const row = state.queue.find(entry => entry.key === item.key);
    row.action = result.action;
    item.draft = {...values, ...result};
    edits.delete(item.key);
    $('#apply-guide').hidden = true;
    renderItem();
    message(actionNames[action] + ' 기록을 저장했습니다.');
  } catch (error) {
    message(error.message, true);
  } finally {
    busy = false;
    const visible = visibleQueue();
    if (!visible.some(row => row.key === selected)) {
      item = null;
      selected = null;
      renderItem();
      if (visible.length) openItem(visible[0].key);
    } else {
      renderQueue();
    }
  }
}

async function exportDecisions() {
  if (busy) return;
  busy = true;
  renderQueue();
  try {
    const result = await api('export', {});
    const quote = value => "'" + value.replaceAll("'", "''") + "'";
    $('#apply-count').textContent = '승인 ' + result.approve + '건 · 제외 ' + result.exclude + '건. 아래 명령으로 로컬 기록에 적용할 수 있습니다.';
    $('#apply-command').textContent = 'python -m pipeline.review_promotions ' + quote(result.file)
      + ' --source-dir ' + quote(result.source_dir) + ' --reviewer ' + quote(result.reviewer);
    $('#apply-guide').hidden = false;
    message('검수 결정 파일을 만들었습니다.');
  } catch (error) {
    message(error.message, true);
  } finally {
    busy = false;
    renderQueue();
  }
}

function recordSelection() {
  const selection = window.getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return;
  const range = selection.getRangeAt(0);
  const node = $('#source-context').firstChild;
  if (range.startContainer === node && range.endContainer === node) {
    exactSelection = node.textContent.slice(range.startOffset, range.endOffset);
  }
}

document.addEventListener('selectionchange', recordSelection);
document.querySelectorAll('[data-copy]').forEach(button => button.addEventListener('click', () => {
  if (!exactSelection || exactSelection.length > 650) {
    message('주변 원문에서 근거 문장을 최대 650자로 선택하세요.', true);
    return;
  }
  const field = form.elements.namedItem(button.dataset.copy);
  field.value = exactSelection;
  if (item) edits.set(item.key, valuesFromForm());
  field.focus();
  message('선택한 원문을 근거 칸에 넣었습니다.');
}));
$('#occurrence').addEventListener('change', event => {
  exactSelection = '';
  $('#source-context').textContent = item.contexts[Number(event.target.value)] || '';
});
$('#queue-filter').addEventListener('change', () => {
  if (busy || !state) return;
  const visible = visibleQueue();
  if (visible.some(row => row.key === selected)) renderQueue();
  else if (visible.length) openItem(visible[0].key);
  else { selected = null; item = null; renderItem(); }
});
form.addEventListener('input', () => {
  if (item) edits.set(item.key, valuesFromForm());
});
form.addEventListener('submit', event => event.preventDefault());
$('#previous').addEventListener('click', () => move(-1));
$('#next').addEventListener('click', () => move(1));
$('#export').addEventListener('click', exportDecisions);
actionButtons.forEach(button => button.addEventListener('click', () => decide(button.dataset.action)));
document.addEventListener('keydown', event => {
  if (!state || !$('#shortcuts').checked || event.repeat || event.isComposing || event.defaultPrevented
      || event.ctrlKey || event.altKey || event.metaKey || event.target.closest?.('input,textarea,select,[contenteditable]')) return;
  const key = event.key.toLowerCase();
  const shortcuts = {j:() => move(1), k:() => move(-1), a:() => decide('approve'), x:() => decide('archive_only'), h:() => decide('hold')};
  if (!Object.hasOwn(shortcuts, key)) return;
  event.preventDefault();
  shortcuts[key]();
});

(async function start() {
  try {
    state = await api('queue');
    $('#reviewer').textContent = state.reviewer + ' · 대기 ' + state.queue.length + '건';
    form.elements.namedItem('channel_id').replaceChildren(makeOption('', '채널 선택'),
      ...state.channels.map(channel => makeOption(channel.channel_id, channel.channel_name)));
    if (state.export_exists) message('이전에 작성한 적용 파일이 있습니다.');
    if (state.queue.length) openItem(state.queue[0].key);
    else renderItem();
  } catch (error) {
    $('#empty-message').textContent = '대기열을 불러오지 못했습니다.';
    message(error.message, true);
  }
})();
