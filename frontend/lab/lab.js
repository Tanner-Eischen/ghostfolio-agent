'use strict';
const $ = (id) => document.getElementById(id);
const records = JSON.parse($('records').textContent);
function add(parent, tag, text, style) {
  const e = document.createElement(tag);
  e.textContent = text;
  if (style) e.className = style;
  parent.append(e);
  return e;
}
function showStage(stages, index) {
  const [label, heading, description, field] = stages[index];
  [...$('steps').children].forEach((node, i) => node.setAttribute('aria-pressed', String(i === index)));
  const target = $('stage');
  target.replaceChildren();
  add(target, 'h3', heading || label);
  add(target, 'p', description);
  if (field) add(target, 'div', field, 'claim');
}
function trace(item) {
  $('query').textContent = item.query;
  $('previous').textContent = item.context.length
    ? 'Previous question · ' + item.context.join(' / ')
    : '';
  const recovery = item.id === 'followup-4';
  const stages = [
    ['Question', 'User request', item.query, item.context[0] ? 'Earlier · ' + item.context[0] : null],
    ['Draft', item.draft_ok ? 'Supported model draft' : 'Proposed answer', item.draft],
    ['Check', item.draft_ok ? 'Draft accepted' : 'Draft withheld', item.reason],
    ['Answer', item.verified ? 'Final checks passed' : 'Could not verify', item.final],
    [
      'History',
      item.history ? 'Saved and restored' : 'History mismatch',
      'The test read the session back and compared both the displayed answer and its verification decision.',
    ],
  ];
  if (item.tools.length)
    stages.splice(recovery ? 3 : 1, 0, [
      'Lookup',
      recovery ? 'A fresh lookup by the app' : 'Tool evidence',
      item.tools.map((t) => t.name).join(', '),
      item.field + ' → ' + item.observed,
    ]);
  else
    stages.splice(1, 0, [
      'Scope',
      'No account selected',
      'Portfolio tools and previous balances were withheld for this turn.',
    ]);
  $('steps').replaceChildren();
  stages.forEach(([title], i) => {
    const button = add($('steps'), 'button', title);
    button.type = 'button';
    const n = document.createElement('span');
    n.textContent = '0' + (i + 1);
    button.prepend(n);
    button.onclick = () => showStage(stages, i);
  });
  showStage(
    stages,
    stages.findIndex((s) => s[0] === 'Check'),
  );
  $('draft').textContent = item.draft;
  $('final').textContent = item.final;
  $('stats').replaceChildren();
  for (const [n, label] of [
    [item.seconds.toFixed(2) + ' s', 'conversation'],
    [item.usage.length, 'model calls'],
    [item.usage.reduce((s, c) => s + c.total_tokens, 0).toLocaleString('en-US'), 'tokens'],
    ['$0', 'provider charges'],
  ]) {
    const st = add($('stats'), 'span', '');
    add(st, 'strong', String(n));
    st.append(label);
  }
  $('usage').textContent = JSON.stringify({ model: item.model, calls: item.usage }, null, 2);
  $('evidence').textContent = JSON.stringify({ calls: item.tools, results: item.outputs }, null, 2);
  $('provenance').textContent =
    'RC3 · ' +
    item.id +
    ' · Repeat 1. Stage order reconstructed from the recorded events. Time and tokens cover the whole conversation.';
}
records.traces.forEach((r, i) => $('example').add(new Option(r.title, String(i))));
$('example').onchange = () => trace(records.traces[Number($('example').value)]);
trace(records.traces[0]);

const modes = [
  ['alone', 'Model alone', 'Independent response without tools or portfolio data.'],
  [
    'tools',
    'Tools available',
    'Raw model draft. The app withholds tools on ambiguous account requests. A JSON submission appears as generated.',
  ],
  [
    'verified',
    'Verification only',
    'The first check either accepts the draft or withholds it. The app still has a chance to recover the answer.',
  ],
  [
    'full',
    'Final answer',
    'The reply displayed after verification and any recovery. Open the evidence to inspect each lookup.',
  ],
];
const panelNotes = {
  heldout:
    'RC4 held these 16 cases aside. RC5 repeated the same questions on the same fictional portfolios.',
  controls:
    'Six familiar cases per model. The owner reviewed three expected behaviors before the original run. An automatic key scores the replies.',
  recheck:
    'Three questions from the controls, repeated after the RC4 account fix and again in RC5. These are repeat tests.',
};
const releases = { rc5: records.comparison, rc4: records.previous };
const grades = {
  pass: 'pass',
  unsupported: 'flagged',
  incomplete: 'incomplete',
  withheld: 'withheld',
  error: 'error',
};
const options = new URLSearchParams(location.search);
let first = options.get('version') === 'rc4' ? 'rc4' : 'rc5';
let mode = 'full';

function setSelected(id, value) {
  for (const button of $(id).children) {
    button.setAttribute('aria-pressed', String(button.value === value));
  }
}

function duration(seconds) {
  return seconds == null
    ? 'unreported'
    : seconds.toLocaleString('en-US', { maximumFractionDigits: 2 }) + ' s';
}

function routeLabel(item) {
  if (mode === 'alone') return 'No tools offered';
  const lookup = item.lookup;
  if (lookup.native && lookup.app_lookup) return 'Model lookup + app fallback';
  if (lookup.native) {
    return mode === 'full' && item.format === 'recovered'
      ? 'Model lookup · App corrected the answer'
      : 'Model lookup';
  }
  if (lookup.app_lookup) return 'App fallback lookup';
  if (!lookup.required) return 'Clarification · tools withheld';
  return 'No lookup recorded';
}

function renderAnswer(container, item, version, primary) {
  const result = add(container, 'div', '', primary ? 'response primary' : 'response alternate');
  result.dataset.version = version;
  const badge = add(result, 'div', '', 'version-line');
  add(badge, 'strong', version.toUpperCase());
  const state = item.grades[mode];
  add(badge, 'span', grades[state], (primary ? 'status ' : 'previous-status ') + state);
  const empty = {
    error: 'Request failed. This attempt stays in the count.',
    withheld: 'The app withheld this draft.',
  };
  add(result, 'p', item[mode].trim() || empty[state] || 'No answer submitted.', 'answer');
  const route = add(result, 'small', routeLabel(item), 'route');
  if (mode !== 'alone' && item.lookup.app_lookup) route.classList.add('fallback');
  const detail = add(result, 'details', '');
  const label = mode === 'alone' ? 'Call receipt' : 'Evidence and timing';
  const summary = add(detail, 'summary', label);
  summary.setAttribute('aria-label', label + ' for ' + item.name + ' in ' + version.toUpperCase());
  const audit =
    mode === 'alone'
      ? item.baseline
      : {
          lookup: item.lookup,
          format: item.format,
          checks: item.checks,
          fields: item.refs,
          saved: item.restored,
          error: item.error,
          inputs: item.toolsUsed,
          outputs: item.evidence,
          execution: item.trace,
          usage: item.usage,
          seconds: item.seconds,
        };
  add(detail, 'pre', JSON.stringify(audit, null, 2)).tabIndex = 0;
}

function issueCounts(scores) {
  return (
    Object.entries(grades)
      .filter(([key]) => key !== 'pass' && scores[key])
      .map(([key, label]) => {
        const count = scores[key];
        return count + ' ' + (key === 'error' && count !== 1 ? 'errors' : label);
      })
      .join(' · ') || 'Every answer matched the key.'
  );
}

function renderScores(container, totals, item, version) {
  const row = add(container, 'div', '', 'result-row');
  row.dataset.version = version;
  const stages = totals.models[item.id];
  const scores = stages[mode];
  const header = add(row, 'div', '', 'version-line');
  add(header, 'strong', version.toUpperCase());
  add(header, 'span', scores.pass + ' / ' + scores.attempts + ' passed', 'count');
  const bar = add(row, 'div', '', 'track');
  bar.setAttribute('aria-hidden', 'true');
  add(bar, 'i', '').style.width = (scores.pass / scores.attempts) * 100 + '%';
  add(row, 'p', issueCounts(scores));
  const time = stages[mode === 'alone' ? 'alone' : 'full'];
  add(row, 'small', duration(time.median_seconds) + ' median · ' + duration(time.p95_seconds) + ' p95');
  const missing = scores.missing_usage
    ? ' · usage missing for ' + scores.missing_usage + (scores.missing_usage === 1 ? ' call' : ' calls')
    : '';
  add(row, 'small', scores.tokens.toLocaleString('en-US') + ' reported tokens' + missing);
  if (mode !== 'alone') {
    const use = totals.by_model_tool_use[item.id];
    const stats = add(row, 'dl', '', 'lookup-stats');
    for (const [name, count] of [
      ['Model', use.native],
      ['App', use.app_lookup],
      ['Covered', use.covered],
    ]) {
      const stat = add(stats, 'div', '');
      add(stat, 'dt', name);
      add(stat, 'dd', count + '/' + use.required);
    }
  }
}

function enableKeyboardScroll() {
  for (const answer of $('answers').querySelectorAll('.answer')) {
    answer.tabIndex = answer.scrollHeight > answer.clientHeight ? 0 : -1;
  }
}

function changes(name) {
  let gained = 0;
  let lost = 0;
  records.comparison[name].cases.forEach((task, index) => {
    const previous = records.previous[name].cases[index];
    task.models.forEach((model, i) => {
      const before = previous.models[i].grades[mode] === 'pass';
      const after = model.grades[mode] === 'pass';
      if (before && !after) lost++;
      if (!before && after) gained++;
    });
  });
  return (
    'Matched by question and model, ' +
    gained +
    (gained === 1 ? ' attempt' : ' attempts') +
    ' gained credit in RC5 and ' +
    lost +
    ' lost credit.'
  );
}

function fillCompare() {
  const name = $('panelGroup').value;
  const index = Number($('task').value);
  const versions = first === 'rc5' ? ['rc5', 'rc4'] : ['rc4', 'rc5'];
  const group = releases[first][name];
  const task = group.cases[index];
  const [, heading, explanation] = modes.find((m) => m[0] === mode);
  $('panelNote').textContent = panelNotes[name];
  $('prompt').textContent = task.query;
  $('topic').textContent = task.id + ' / ' + task.topic;
  $('expected').textContent =
    JSON.stringify(task.key, null, 2) +
    '\n\n' +
    (task.review || 'Automatic key. No human grade for this question.');
  $('viewNote').textContent = explanation;
  $('groupTotal').textContent = heading + ' · ' + group.cases.length + ' cases per model';
  $('changes').textContent = changes(name);
  $('scoreNote').textContent =
    mode === 'alone'
      ? 'Times and tokens cover the independent baseline. All calls used free community inference.'
      : 'The draft, first check and final answer share one app run. Timing and tokens cover that entire request. Lookup counts exclude clarifications. A model request and an app fallback can occur on the same turn.';
  setSelected('views', mode);
  setSelected('releases', first);
  $('answers').replaceChildren();
  $('totals').replaceChildren();
  $('setScore').replaceChildren();
  for (const version of versions) {
    const { totals, attempts } = releases[version][name].totals;
    const count = add($('setScore'), 'div', '', 'set-count');
    count.dataset.version = version;
    add(count, 'strong', version.toUpperCase());
    add(count, 'span', totals[mode].pass + ' / ' + attempts + ' passed');
  }
  task.models.forEach((model, i) => {
    const box = add($('answers'), 'article', '', 'panel');
    add(box, 'h3', model.name);
    const summary = add($('totals'), 'article', '', 'panel');
    add(summary, 'h3', model.name);
    for (const version of versions) {
      const panel = releases[version][name];
      const item = panel.cases[index].models[i];
      renderAnswer(box, item, version, version === first);
      renderScores(summary, panel.totals, item, version);
    }
  });
  enableKeyboardScroll();
  $('announcement').textContent = [
    task.query,
    heading,
    first.toUpperCase() + ' first',
    ...task.models.map((model) => model.name + ' ' + grades[model.grades[mode]]),
  ].join('. ');
}

function fillTasks(requestedId) {
  const group = records.comparison[$('panelGroup').value];
  $('task').replaceChildren();
  group.cases.forEach((item, i) => $('task').add(new Option(item.id + ' · ' + item.query, String(i))));
  const requested = group.cases.findIndex((task) => task.id === requestedId);
  const fallback = group.cases.findIndex((task) => ['split', 'partial', 'total'].includes(task.id));
  $('task').value = String(requested >= 0 ? requested : Math.max(0, fallback));
  fillCompare();
}

for (const [key, name] of modes) {
  const button = add($('views'), 'button', name);
  button.value = key;
  button.type = 'button';
  button.onclick = () => {
    mode = key;
    fillCompare();
  };
}
for (const button of $('releases').children) {
  button.onclick = () => {
    first = button.value;
    fillCompare();
  };
}
$('panelGroup').onchange = () => fillTasks();
$('task').onchange = fillCompare;

function display(compare) {
  $('compare').hidden = !compare;
  $('execution').hidden = compare;
  $('showTrace').setAttribute('aria-pressed', String(!compare));
  $('showCompare').setAttribute('aria-pressed', String(compare));
  if (compare) enableKeyboardScroll();
}
$('showCompare').onclick = () => {
  display(true);
  history.replaceState(null, '', '#models');
};
$('showTrace').onclick = () => {
  display(false);
  history.replaceState(null, '', '#trace');
};
window.addEventListener('hashchange', () => display(location.hash === '#models'));
window.addEventListener('resize', enableKeyboardScroll);
display(location.hash === '#models');
const panel = $('panelGroup');
if ([...panel.options].some((option) => option.value === options.get('panel'))) {
  panel.value = options.get('panel');
}
fillTasks(options.get('case'));
