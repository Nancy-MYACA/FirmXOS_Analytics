/* js/intake/pipeline_stages.js — Pipeline & Stage tab (browser side).
   Moved from the standalone FirmXos_NewLeads app; originally the page of
   generate_pipeline_stage_report.py. Data comes from /api/intake/pipeline-stages.
   When the server is rebuilding the report in the background, this checks back
   every 15 s and swaps the new data in, keeping every filter you have set.

   Payload shape (compact, index-based):
     cases: [acct, name, matter#, added, cs, clio, mstage, ghlcs, cm, contactId, clioMatterId]
     opps:  [case, pipeline, stage, status, daysOnPipeline, daysInStage, stageDate, created]
     pipelines/stages/cs/mstage/ghlcs/cm: string tables the rows index into          */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };
  var app = $('ps-app');
  if (!app) return;

  var ST = ['open', 'won', 'lost', 'abandoned', 'other'];
  var PAGE_SIZE = 200;

  // ---- state -------------------------------------------------------------
  var D = null, C = [], O = [], byCase = [], pAcct = {};
  var CASE_COLS = [], OPP_COLS = [];
  var view = 'case', sortK = null, sortDir = 1, page = 0;
  var FC = [], FO = [], FOset = new Set();
  var debounce = null, pollTimer = null;
  var POLL_MS = 15000;

  // ---- helpers -----------------------------------------------------------
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function med(a) {
    if (!a.length) return null;
    a = a.slice().sort(function (x, y) { return x - y; });
    var m = a.length >> 1;
    return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
  }
  function ageCls(d) { return d == null ? '' : d < 14 ? 'age1' : d <= 30 ? 'age2' : 'age3'; }
  function fmtD(d) { return d == null ? '' : (d < 1 ? '<1' : String(Math.round(d))); }
  function pName(i) { return D.pipelines[i].split('|').slice(1).join('|'); }
  function pCmp(x, y) {
    return ((pAcct[x] || 0) - (pAcct[y] || 0)) ||
      D.pipelines[x].localeCompare(D.pipelines[y], undefined, { numeric: true });
  }
  function opt(sel, items, allLabel) {
    sel.innerHTML = (allLabel ? '<option value="">' + esc(allLabel) + '</option>' : '') +
      items.map(function (it) { return '<option value="' + esc(it[0]) + '">' + esc(it[1]) + '</option>'; }).join('');
  }
  function fmtWhen(iso) {
    var d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  }

  // ---- columns -----------------------------------------------------------
  // {l: label, f: sort/csv value, h: cell html, n: numeric, clio: Clio-only, def: default sort}
  function col(l, f, h, opts) {
    opts = opts || {};
    return { l: l, f: f, h: h || function (i) { return esc(f(i)); }, n: !!opts.n, clio: !!opts.clio, def: !!opts.def };
  }
  function links(acct, cid, mid) {
    var out = cid ? '<a target="_blank" rel="noopener" href="https://app.gohighlevel.com/v2/location/' +
      encodeURIComponent(D.accounts[acct].loc) + '/contacts/detail/' + encodeURIComponent(cid) + '">GHL</a>' : '';
    if (mid) out += ' · <a target="_blank" rel="noopener" href="https://app.clio.com/nc/#/matters/' + encodeURIComponent(mid) + '">Clio</a>';
    return out;
  }
  function caseOpps(i) {
    return byCase[i].filter(function (k) { return FOset.has(k); })
      .sort(function (a, b) { return (O[b][5] || 0) - (O[a][5] || 0); });
  }
  function longest(i) {
    var v = caseOpps(i).map(function (k) { return O[k][5]; }).filter(function (x) { return x != null; });
    return v.length ? Math.max.apply(null, v) : null;
  }
  function ppList(i) {
    var ks = caseOpps(i);
    if (!ks.length) return '<span class="none">Not in any ' + ($('fStat').value === '0' ? 'open ' : '') + 'pipeline</span>';
    return ks.map(function (k) {
      var o = O[k];
      return '<span class="pp"><b>' + esc(pName(o[1])) + '</b> › ' + esc(D.stages[o[2]]) +
        (o[3] ? ' <span class="il-chip s' + o[3] + '">' + ST[o[3]] + '</span>' : '') +
        ' <span class="d">· in stage</span> <span class="' + ageCls(o[5]) + '">' + fmtD(o[5]) + 'd</span>' +
        ' <span class="d">· on pipeline ' + fmtD(o[4]) + 'd</span></span>';
    }).join('');
  }

  function buildColumns() {
    var keep = function (c) { return D.clioAvailable || !c.clio; };
    CASE_COLS = [
      col('Sub-account', function (i) { return D.accounts[C[i][0]].label; }),
      col('Client', function (i) { return C[i][1]; }),
      col('Matter #', function (i) { return C[i][2]; }),
      col('Pipelines', function (i) { return caseOpps(i).length; }, null, { n: true }),
      col('Pipeline › Stage (days in stage · days on pipeline)', function (i) {
        return caseOpps(i).map(function (k) {
          return pName(O[k][1]) + ' > ' + D.stages[O[k][2]] + ' (' + fmtD(O[k][5]) + 'd in stage, ' + fmtD(O[k][4]) + 'd on pipeline)';
        }).join(' | ');
      }, ppList),
      col('Longest in stage', longest, function (i) {
        var m = longest(i); return '<span class="' + ageCls(m) + '">' + fmtD(m) + '</span>';
      }, { n: true, def: true }),
      col('Client / File Status (Clio)', function (i) { return D.cs[C[i][4]]; },
        function (i) { return '<span class="wrap">' + esc(D.cs[C[i][4]]) + '</span>'; }, { clio: true }),
      col('Clio matter', function (i) { return C[i][5]; }, null, { clio: true }),
      col('Clio matter stage', function (i) { return D.mstage[C[i][6]]; }, null, { clio: true }),
      col('GHL Client Status', function (i) { return D.ghlcs[C[i][7]]; }),
      col('Case Manager', function (i) { return D.cm[C[i][8]]; }),
      col('Contact created', function (i) { return C[i][3]; }),
      col('Links', function () { return ''; }, function (i) { return links(C[i][0], C[i][9], C[i][10]); })
    ].filter(keep);

    var oc = function (k) { return C[O[k][0]]; };
    OPP_COLS = [
      col('Sub-account', function (k) { return D.accounts[oc(k)[0]].label; }),
      col('Client', function (k) { return oc(k)[1]; }),
      col('Matter #', function (k) { return oc(k)[2]; }),
      col('Pipeline', function (k) { return pName(O[k][1]); }),
      col('Stage', function (k) { return D.stages[O[k][2]]; }),
      col('Opp status', function (k) { return ST[O[k][3]]; },
        function (k) { return '<span class="il-chip s' + O[k][3] + '">' + ST[O[k][3]] + '</span>'; }),
      col('Days on pipeline', function (k) { return O[k][4]; },
        function (k) { return '<span class="' + ageCls(O[k][4]) + '">' + fmtD(O[k][4]) + '</span>'; }, { n: true }),
      col('Days in stage', function (k) { return O[k][5]; },
        function (k) { return '<span class="' + ageCls(O[k][5]) + '">' + fmtD(O[k][5]) + '</span>'; }, { n: true, def: true }),
      col('In stage since', function (k) { return O[k][6]; }),
      col('Opp created', function (k) { return O[k][7]; }),
      col('Client / File Status (Clio)', function (k) { return D.cs[oc(k)[4]]; }, null, { clio: true }),
      col('Clio matter', function (k) { return oc(k)[5]; }, null, { clio: true }),
      col('GHL Client Status', function (k) { return D.ghlcs[oc(k)[7]]; }),
      col('Case Manager', function (k) { return D.cm[oc(k)[8]]; }),
      col('Links', function () { return ''; }, function (k) { var c = oc(k); return links(c[0], c[9], c[10]); })
    ].filter(keep);
  }

  // ---- account cards -----------------------------------------------------
  function cards() {
    var sel = $('fAcct').value;
    $('cards').innerHTML = D.accounts.map(function (a, i) {
      var inn = 0, ds = [];
      C.forEach(function (c, j) {
        if (c[0] !== i) return;
        if (byCase[j].some(function (k) { return O[k][3] === 0; })) inn++;
        byCase[j].forEach(function (k) { if (O[k][3] === 0 && O[k][5] != null) ds.push(O[k][5]); });
      });
      return '<div class="il-card' + (sel === String(i) ? ' il-card--selected' : '') + '" data-a="' + i + '" role="button" tabindex="0">' +
        '<h3>' + esc(a.label) + (a.ok ? '' : ' <span class="err">error</span>') + '</h3>' +
        '<div class="big">' + a.cases.toLocaleString() + '</div>' +
        '<div class="m">cases tagged <b>' + esc(a.tag) + '</b>' +
          (a.ghl_total != null && a.ghl_total !== a.cases ? ' (GHL search says ' + a.ghl_total + ')' : '') + '</div>' +
        '<div class="m">' + inn.toLocaleString() + ' in an open pipeline · <span class="none">' +
          (a.cases - inn).toLocaleString() + ' in none</span></div>' +
        '<div class="m">median ' + fmtD(med(ds)) + ' days in stage across ' + ds.length.toLocaleString() + ' open pipeline entries</div>' +
        (a.error ? '<div class="err">' + esc(a.error) + '</div>' : '') + '</div>';
    }).join('');
  }

  // ---- filters -----------------------------------------------------------
  function onAcct() {
    var a = $('fAcct').value;
    var used = new Set(O.filter(function (o) { return a === '' || String(C[o[0]][0]) === a; }).map(function (o) { return o[1]; }));
    opt($('fPipe'), Array.from(used).sort(pCmp).map(function (p) {
      return [p, a === '' ? D.pipelines[p].replace('|', ' · ') : pName(p)];
    }), 'All pipelines');
    var cms = Array.from(new Set(C.filter(function (c) { return a === '' || String(c[0]) === a; })
      .map(function (c) { return D.cm[c[8]]; }).filter(Boolean))).sort();
    opt($('fCm'), [['-', '(blank)']].concat(cms.map(function (v) { return [v, v]; })), 'All');
    cards();
    onPipe();
  }

  function onPipe() {
    var p = $('fPipe').value, ss;
    if (p !== '') {
      ss = (D.stageOrder[p] || []).slice();
      O.forEach(function (o) { if (String(o[1]) === p && ss.indexOf(o[2]) < 0) ss.push(o[2]); });
    } else {
      ss = D.stages.map(function (_, i) { return i; })
        .sort(function (x, y) { return D.stages[x].localeCompare(D.stages[y]); });
    }
    var names = Array.from(new Set(ss.map(function (i) { return D.stages[i]; })));
    opt($('fStage'), names.map(function (n) { return [n, n]; }), 'All stages');
    run();
  }

  function filt() {
    var a = $('fAcct').value, p = $('fPipe').value, s = $('fStage').value, st = $('fStat').value,
      inn = $('fIn').value, cs = $('fCs').value, cl = $('fClio').value, cm = $('fCm').value,
      dd = parseFloat($('fDays').value) || 0, q = $('fQ').value.trim().toLowerCase();
    var oppFilter = p !== '' || s !== '' || dd > 0;
    var okO = function (o) {
      return (p === '' || String(o[1]) === p) && (s === '' || D.stages[o[2]] === s) &&
        (st === '' || String(o[3]) === st) && (!dd || (o[5] || 0) >= dd);
    };
    FC = []; FO = [];
    C.forEach(function (c, i) {
      if (a !== '' && String(c[0]) !== a) return;
      if (cs !== '' && (cs === '-' ? D.cs[c[4]] : D.cs[c[4]] !== cs)) return;
      if (cl !== '' && (cl === '-' ? c[5] : c[5] !== cl)) return;
      if (cm !== '' && (cm === '-' ? D.cm[c[8]] : D.cm[c[8]] !== cm)) return;
      if (q && c[1].toLowerCase().indexOf(q) < 0 && String(c[2]).toLowerCase().indexOf(q) < 0) return;
      var anyOpen = byCase[i].some(function (k) { return O[k][3] === 0; });
      if (inn === 'y' && !anyOpen) return;
      if (inn === 'n' && anyOpen) return;
      var mo = byCase[i].filter(function (k) { return okO(O[k]); });
      if (oppFilter && !mo.length) return;
      FC.push(i);
      mo.forEach(function (k) { FO.push(k); });
    });
  }

  // ---- stage summary -----------------------------------------------------
  function summaryRow(cls, p, s, label, os) {
    var n = new Set(os.map(function (o) { return o[0]; })).size;
    var ds = os.map(function (o) { return o[5]; }).filter(function (x) { return x != null; });
    var dp = os.map(function (o) { return o[4]; }).filter(function (x) { return x != null; });
    var mx = ds.length ? Math.max.apply(null, ds) : null, m = med(ds);
    var over30 = ds.filter(function (x) { return x > 30; }).length;
    return '<tr class="' + cls + '" data-p="' + p + '" data-s="' + s + '"><td>' + esc(label) + '</td>' +
      '<td class="n">' + n.toLocaleString() + '</td>' +
      '<td class="n ' + ageCls(m) + '">' + fmtD(m) + '</td>' +
      '<td class="n ' + ageCls(mx) + '">' + fmtD(mx) + '</td>' +
      '<td class="n">' + (over30 || '') + '</td>' +
      '<td class="n">' + fmtD(med(dp)) + '</td></tr>';
  }

  function summary() {
    var by = {};
    FO.forEach(function (k) {
      var o = O[k];
      by[o[1]] = by[o[1]] || {};
      (by[o[1]][o[2]] = by[o[1]][o[2]] || []).push(o);
    });
    var pls = Object.keys(by).map(Number).sort(pCmp), multi = $('fAcct').value === '';
    var h = '<tr><th>Pipeline / Stage</th><th class="n">Cases</th><th class="n">Median days in stage</th>' +
      '<th class="n">Oldest in stage</th><th class="n">&gt; 30 days in stage</th><th class="n">Median days on pipeline</th></tr>';
    pls.forEach(function (p) {
      var all = [];
      Object.keys(by[p]).forEach(function (s) { all = all.concat(by[p][s]); });
      h += summaryRow('pl', p, '', multi ? D.pipelines[p].replace('|', ' · ') : pName(p), all);
      var order = (D.stageOrder[p] || []).slice();
      Object.keys(by[p]).map(Number).forEach(function (s) { if (order.indexOf(s) < 0) order.push(s); });
      order.forEach(function (s) { if (by[p][s]) h += summaryRow('st', p, s, D.stages[s], by[p][s]); });
    });
    var none = FC.filter(function (i) { return !byCase[i].some(function (k) { return O[k][3] === 0; }); }).length;
    if ($('fPipe').value === '' && $('fStage').value === '' && none) {
      h += '<tr class="pl" data-none="1"><td>Not in any open pipeline</td><td class="n">' + none.toLocaleString() + '</td><td colspan="4"></td></tr>';
    }
    $('sum').innerHTML = (pls.length || none) ? h : '<tr><td>No cases match the filters.</td></tr>';
  }

  function onSummaryClick(ev) {
    var tr = ev.target.closest('tr');
    if (!tr) return;
    if (tr.dataset.none) { $('fIn').value = 'n'; run(); return; }
    if (tr.dataset.p === undefined) return;
    if ($('fAcct').value === '') { $('fAcct').value = String(pAcct[tr.dataset.p]); onAcct(); }
    $('fPipe').value = tr.dataset.p;
    onPipe();
    $('fStage').value = tr.dataset.s !== '' ? D.stages[tr.dataset.s] : '';
    run();
  }

  // ---- detail table ------------------------------------------------------
  function currentCols() { return view === 'case' ? CASE_COLS : OPP_COLS; }
  function defaultSort(cols) { var i = cols.findIndex(function (c) { return c.def; }); return i < 0 ? 0 : i; }

  function detail() {
    var cols = currentCols(), list = (view === 'case' ? FC : FO).slice();
    var k = sortK == null ? defaultSort(cols) : sortK, dir = sortK == null ? -1 : sortDir;
    list.sort(function (a, b) {
      var x = cols[k].f(a), y = cols[k].f(b);
      if (x == null || x === '') return 1;
      if (y == null || y === '') return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * dir;
    });
    var pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    if (page >= pages) page = pages - 1;
    var h = '<tr>' + cols.map(function (c, i) {
      return '<th class="' + (c.n ? 'n' : '') + '" data-k="' + i + '">' + esc(c.l) + (i === k ? (dir > 0 ? ' ▲' : ' ▼') : '') + '</th>';
    }).join('') + '</tr>';
    list.slice(page * PAGE_SIZE, page * PAGE_SIZE + PAGE_SIZE).forEach(function (x) {
      h += '<tr>' + cols.map(function (c) { return '<td class="' + (c.n ? 'n' : '') + '">' + c.h(x) + '</td>'; }).join('') + '</tr>';
    });
    $('det').innerHTML = h;
    $('det').dataset.sortK = k;
    $('det').dataset.sortDir = dir;
    $('title').textContent = view === 'case' ? 'Cases' : 'Pipeline entries';
    $('cnt').textContent = view === 'case'
      ? FC.length.toLocaleString() + ' cases match · ' + FO.length.toLocaleString() + ' pipeline entries'
      : FO.length.toLocaleString() + ' pipeline entries for ' + FC.length.toLocaleString() + ' cases';
    $('pager').innerHTML = '<button type="button" class="il-btn" data-act="prev"' + (page ? '' : ' disabled') + '>‹ Prev</button> Page ' +
      (page + 1) + ' of ' + pages + ' <button type="button" class="il-btn" data-act="next"' + (page < pages - 1 ? '' : ' disabled') + '>Next ›</button>';
  }

  function onHeaderClick(ev) {
    var th = ev.target.closest('th[data-k]');
    if (!th) return;
    var cols = currentCols(), nk = Number(th.dataset.k);
    var k = Number($('det').dataset.sortK), dir = Number($('det').dataset.sortDir);
    sortDir = nk === k ? -dir : (cols[nk].n ? -1 : 1);
    sortK = nk;
    detail();
  }

  function onPagerClick(ev) {
    var b = ev.target.closest('button[data-act]');
    if (!b || b.disabled) return;
    page += b.dataset.act === 'next' ? 1 : -1;
    detail();
  }

  function setView(v) {
    view = v; sortK = null; page = 0;
    $('vCase').classList.toggle('il-btn--on', v === 'case');
    $('vOpp').classList.toggle('il-btn--on', v === 'opp');
    detail();
  }

  function run() { page = 0; filt(); FOset = new Set(FO); summary(); detail(); }

  function resetFilters() {
    ['fAcct', 'fCs', 'fClio', 'fIn', 'fDays', 'fQ', 'fStat'].forEach(function (i) { $(i).value = ''; });
    onAcct();
  }

  function exportCsv() {
    var cols = currentCols().filter(function (c) { return c.l !== 'Links'; });
    // Export-only: the GHL Contact ID right after Matter # (every case on this tab is a GHL contact).
    var idCol = { l: 'GHL Contact ID', f: view === 'case'
      ? function (i) { return C[i][9]; }
      : function (k) { return C[O[k][0]][9]; } };
    var at = cols.findIndex(function (c) { return c.l === 'Matter #'; });
    cols.splice(at < 0 ? cols.length : at + 1, 0, idCol);
    var list = view === 'case' ? FC : FO;
    var q = function (v) { return '"' + String(v == null ? '' : v).replace(/"/g, '""') + '"'; };
    var lines = [cols.map(function (c) { return q(c.l); }).join(',')];
    list.forEach(function (x) { lines.push(cols.map(function (c) { return q(c.f(x)); }).join(',')); });
    var blob = new Blob(['﻿' + lines.join('\r\n')], { type: 'text/csv' });
    var url = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = url; a.download = 'pipeline_stage_report_' + view + '.csv';
    document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
  }

  // ---- loading -----------------------------------------------------------
  function renderAlerts() {
    var box = $('ps-alerts');
    box.textContent = '';
    (D.warnings || []).forEach(function (w) {
      var div = document.createElement('div');
      div.className = 'il-alert il-alert--warn';
      div.textContent = w;
      box.appendChild(div);
    });
  }

  // ---- keep filters across a data swap --------------------------------------
  var FILTER_IDS = ['fAcct', 'fPipe', 'fStage', 'fStat', 'fIn', 'fCs', 'fClio', 'fCm', 'fDays', 'fQ'];
  function saveFilters() {
    var out = {};
    FILTER_IDS.forEach(function (id) { out[id] = $(id).value; });
    return out;
  }
  function setIfPresent(id, value) {
    var el = $(id);
    if (value == null || value === '') return;
    if (el.tagName === 'SELECT' && !Array.prototype.some.call(el.options, function (o) { return o.value === value; })) return;
    el.value = value;
  }

  function init(data, keep) {
    D = data; C = D.cases; O = D.opps;
    byCase = C.map(function () { return []; });
    O.forEach(function (o, i) { byCase[o[0]].push(i); });
    pAcct = {};
    O.forEach(function (o) { pAcct[o[1]] = C[o[0]][0]; });
    buildColumns();

    document.querySelectorAll('.clio-only').forEach(function (el) { el.hidden = !D.clioAvailable; });
    $('snote').textContent = D.clioAvailable ? '' : (D.clioNote || '');
    $('gen').textContent = (D.refreshing ? 'Updating in background… · ' : '') +
      'Pulled ' + fmtWhen(D.fetchedAt) + ' · ' + C.length.toLocaleString() + ' cases';
    $('gen').classList.toggle('freshness--updating', !!D.refreshing);
    renderAlerts();

    opt($('fAcct'), D.accounts.map(function (a, i) { return [i, a.label]; }), 'All sub-accounts');
    opt($('fCs'), [['-', '(blank)']].concat(Array.from(new Set(C.map(function (c) { return D.cs[c[4]]; }).filter(Boolean))).sort()
      .map(function (v) { return [v, v]; })), 'All');
    keep = keep || {};
    ['fStat', 'fIn', 'fClio', 'fDays', 'fQ', 'fCs', 'fAcct'].forEach(function (id) { setIfPresent(id, keep[id]); });

    app.hidden = false;
    $('ps-export').disabled = false;
    onAcct();                                   // rebuilds the pipeline + case manager lists
    setIfPresent('fCm', keep.fCm);
    if (keep.fPipe) { setIfPresent('fPipe', keep.fPipe); onPipe(); }
    if (keep.fStage || keep.fCm) { setIfPresent('fStage', keep.fStage); run(); }
  }

  function setStatus(kind, message) {
    var box = $('ps-status');
    if (kind === 'loading' && box.querySelector('.loading-panel')) return;   // keep the first-load panel
    box.textContent = '';
    if (kind === 'ok') return;
    var div = document.createElement('div');
    if (kind === 'loading') {
      div.className = 'loading-panel';
      var sp = document.createElement('div');
      sp.className = 'spinner';
      var txt = document.createElement('strong');
      txt.textContent = message;
      div.appendChild(sp);
      div.appendChild(txt);
    } else {
      div.className = 'il-alert il-alert--error';
      div.textContent = message;
    }
    box.appendChild(div);
  }

  function load(force, quiet) {
    var btn = $('ps-refresh'), label = btn.querySelector('span');
    clearTimeout(pollTimer);
    if (!quiet) {
      btn.disabled = true;
      label.textContent = 'Refreshing…';
      if (D) app.classList.add('is-busy');
      else setStatus('loading', 'Pulling cases and pipelines from GHL… this can take a minute or two.');
    }

    fetch(app.dataset.src + (force ? '?refresh=1' : ''), {
      credentials: 'same-origin', headers: { 'Accept': 'application/json' }
    }).then(function (resp) {
      if (resp.status === 401) { window.location.href = app.dataset.login; return null; }
      return resp.json().catch(function () { return null; }).then(function (body) {
        if (!resp.ok || !body) throw new Error((body && body.error) || ('HTTP ' + resp.status));
        return body;
      });
    }).then(function (body) {
      if (!body) return;
      var changed = !D || body.fetchedAt !== D.fetchedAt || !!body.refreshing !== !!D.refreshing;
      setStatus('ok');
      if (changed) init(body, D ? saveFilters() : null);
      if (body.refreshing) pollTimer = setTimeout(function () { load(false, true); }, POLL_MS);
    }).catch(function (err) {
      if (quiet && D) return;                   // keep showing the last good data
      setStatus('error', 'Could not load the report: ' + err.message);
    }).finally(function () {
      if (quiet) return;
      btn.disabled = false;
      label.textContent = 'Refresh';
      app.classList.remove('is-busy');
    });
  }

  // ---- wire up (once) ----------------------------------------------------
  ['fStage', 'fStat', 'fIn', 'fCs', 'fClio', 'fCm'].forEach(function (i) { $(i).addEventListener('change', run); });
  $('fAcct').addEventListener('change', onAcct);
  $('fPipe').addEventListener('change', onPipe);
  ['fDays', 'fQ'].forEach(function (i) {
    $(i).addEventListener('input', function () { clearTimeout(debounce); debounce = setTimeout(run, 250); });
  });
  $('fReset').addEventListener('click', resetFilters);
  $('vCase').addEventListener('click', function () { setView('case'); });
  $('vOpp').addEventListener('click', function () { setView('opp'); });
  $('sum').addEventListener('click', onSummaryClick);
  $('det').addEventListener('click', onHeaderClick);
  $('pager').addEventListener('click', onPagerClick);
  $('ps-export').addEventListener('click', exportCsv);
  $('ps-refresh').addEventListener('click', function () { load(true, false); });
  $('cards').addEventListener('click', function (ev) {
    var card = ev.target.closest('.il-card');
    if (!card) return;
    $('fAcct').value = $('fAcct').value === card.dataset.a ? '' : card.dataset.a;
    onAcct();
  });
  $('cards').addEventListener('keydown', function (ev) {
    if ((ev.key === 'Enter' || ev.key === ' ') && ev.target.classList.contains('il-card')) { ev.preventDefault(); ev.target.click(); }
  });

  load(false, false);
})();
