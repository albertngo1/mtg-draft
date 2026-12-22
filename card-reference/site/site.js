/* MTG Card Reference — static site behaviour.
   Copied to /docs/assets/site.js by card-reference/build_site.py.
   No dependencies; degrades to a plain readable page if JS is off. */
(function () {
  'use strict';

  /* ---- links to a section land right under the sticky bar, however many rows it takes ---- */
  var bar = document.querySelector('.stick');
  function fitBar() {
    document.documentElement.style.setProperty('--bar', bar.offsetHeight + 'px');
  }
  if (bar) {
    fitBar();
    if (window.ResizeObserver) new ResizeObserver(fitBar).observe(bar);
    else window.addEventListener('resize', fitBar);
  }

  /* ---- a set page has two tabs, the cards and the guide. An address with #brief, #guide or any
     heading inside the guide opens the guide, so old links still work. ---- */
  var cards = document.getElementById('cards'), guide = document.getElementById('guide');
  function showTab() {
    if (!cards) return;
    var to = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    var inGuide = !!to && guide.contains(to);
    cards.hidden = inGuide;
    guide.hidden = !inGuide;
    document.querySelectorAll('.tabs a[data-tab]').forEach(function (a) {
      if ((a.dataset.tab === 'guide') === inGuide) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
    if (inGuide && to !== guide) to.scrollIntoView(); else if (inGuide) window.scrollTo(0, 0);
  }
  showTab();
  window.addEventListener('hashchange', showTab);

  /* ---- section links: tiles only get their real height near the screen, so a section
     moves while the page scrolls to it. Jump there and hold it for a few frames. ---- */
  function jumpTo(hash) {
    var to = hash.length > 1 && document.getElementById(hash.slice(1)), frames = 30;
    if (!to || !to.scrollIntoView) return false;
    (function hold() {
      to.scrollIntoView({ behavior: 'instant' });
      if (frames--) requestAnimationFrame(hold);
    })();
    return true;
  }
  document.querySelectorAll('.jump a').forEach(function (a) {
    a.addEventListener('click', function (e) {
      var hash = a.getAttribute('href');
      if (!jumpTo(hash)) return;
      e.preventDefault();
      history.pushState(null, '', hash);
    });
  });
  if (location.hash) window.addEventListener('load', function () { jumpTo(location.hash); });

  /* ---- the cards: search, rarity, order, and three ways to show them ---- */
  var input = document.getElementById('q');
  if (!input) return;

  var tiles = Array.prototype.slice.call(document.querySelectorAll('.tile'));
  var sections = Array.prototype.slice.call(document.querySelectorAll('.cardsection'));
  var counter = document.getElementById('count');
  var empty = document.querySelector('.empty');
  var board = document.getElementById('tiers');
  var dialog = document.getElementById('card');
  var total = tiles.length;
  var rarity = '', view = 'cards', savedY = null;
  tiles.forEach(function (t, i) { t.pick = i; });

  // What you chose stays on this device. Storage can be off (private windows).
  function recall(key) { try { return localStorage.getItem('mtg:' + key); } catch (e) { return null; } }
  function remember(key, v) { try { localStorage.setItem('mtg:' + key, v); } catch (e) { /* not kept */ } }

  // Lower case, accents and punctuation dropped: "Jean-Luc" finds "jean luc".
  function norm(s) {
    return String(s).toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')
      .replace(/[^a-z0-9]+/g, ' ').trim();
  }
  var names = tiles.map(function (el) { return norm(el.dataset.name || ''); });
  // Full-text haystack (name, stats and every note), built on first need and cached.
  function hay(i) {
    var el = tiles[i];
    if (el._q === undefined) el._q = norm(el.textContent || '');
    return el._q;
  }

  // Comma-separated terms, any of which may match, so a pack's names typed in one
  // go ("picard, holodeck, odo") leave just those tiles. Each term matches card
  // names first; a term that names no card falls back to the full text, where
  // all of its words must appear.
  function match(query) {
    var terms = query.split(',').map(norm).filter(Boolean);
    var hit = {}, byText = false;
    terms.forEach(function (term) {
      var named = false;
      for (var i = 0; i < names.length; i++) {
        if (names[i].indexOf(term) !== -1) { hit[i] = true; named = true; }
      }
      if (named) return;
      var words = term.split(' ');
      for (var j = 0; j < tiles.length; j++) {
        var h = hay(j), ok = true;
        for (var w = 0; w < words.length; w++) if (h.indexOf(words[w]) === -1) { ok = false; break; }
        if (ok) { hit[j] = true; byText = true; }
      }
    });
    return terms.length ? { hit: hit, byText: byText } : null;
  }

  function apply(fromQuery) {
    var m = match(input.value);
    var filtering = !!m || !!rarity;
    var shown = 0;
    if (filtering && savedY === null) savedY = window.scrollY;

    for (var i = 0; i < tiles.length; i++) {
      var el = tiles[i];
      var ok = (!m || m.hit[i]) && (!rarity || el.dataset.rarity === rarity);
      el.hidden = !ok;
      if (ok) shown++;
    }
    sections.forEach(function (sec) {
      var vis = sec.querySelectorAll('.tile:not([hidden])').length;
      sec.hidden = vis === 0;
      sec.querySelector('h2 .n').textContent = vis === Number(sec.dataset.total) ? vis : vis + ' of ' + sec.dataset.total;
      document.querySelector('.jump a[href="#' + sec.id + '"]').style.opacity = sec.hidden ? '.35' : '';
    });

    // While a search or rarity filter is on, the color pairs step aside so the
    // matching cards are the first thing under the bar.
    document.body.classList.toggle('filtering', filtering);
    counter.textContent = filtering
      ? shown + ' of ' + total + (m && m.byText ? ', found in the notes' : '')
      : total + ' cards';
    empty.classList.toggle('show', shown === 0);
    if (view === 'tiers') drawTiers();

    if (filtering && fromQuery) window.scrollTo(0, 0);
    if (!filtering && savedY !== null) { window.scrollTo(0, savedY); savedY = null; }
  }

  var byWinRate = function (a, b) { return (Number(b.dataset.gih) || -1) - (Number(a.dataset.gih) || -1) || a.pick - b.pick; };
  function sortCards(order) {
    sections.forEach(function (sec) {
      var grid = sec.querySelector('.grid');
      Array.prototype.slice.call(grid.querySelectorAll('.tile'))
        .sort(order === 'wr' ? byWinRate : function (a, b) { return a.pick - b.pick; })
        .forEach(function (t) { grid.appendChild(t); });
    });
  }

  function make(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function colorName(sec, cls) {
    var el = make('span', cls);
    el.appendChild(make('i', 'pip ' + sec.dataset.dot));
    el.appendChild(document.createTextNode(sec.querySelector('h2').childNodes[1].textContent));
    return el;
  }

  /* Grades down, colors across, best card first in every box. */
  function drawTiers() {
    board.textContent = '';
    board.style.setProperty('--cols', sections.length);
    board.appendChild(make('span', 'h'));
    sections.forEach(function (sec) { board.appendChild(colorName(sec, 'h')); });
    [['a', 'A'], ['b', 'B'], ['c', 'C'], ['d', 'D'], ['f', 'F'], ['none', '\u2013']].forEach(function (tier) {
      var rows = sections.map(function (sec) {
        return Array.prototype.slice.call(sec.querySelectorAll('.tile:not([hidden])'))
          .filter(function (t) { return t.querySelector('.grade.t-' + tier[0]); }).sort(byWinRate);
      });
      if (!rows.some(function (r) { return r.length; })) return;
      var letter = make('span', 't t-' + tier[0]);
      letter.appendChild(make('b', '', tier[1]));
      board.appendChild(letter);
      rows.forEach(function (row, n) {
        var box = make('div');
        if (row.length) box.appendChild(colorName(sections[n], 'color'));
        row.forEach(function (t) {
          var b = make('button', 'mini');
          b.type = 'button';
          b.title = t.querySelector('.cname').textContent;
          var img = make('img');
          img.loading = 'lazy'; img.alt = '';
          img.src = t.querySelector('img').src.replace('scryfall.io/normal/', 'scryfall.io/small/');
          b.appendChild(img);
          b.appendChild(make('b', '', b.title));
          b.appendChild(t.querySelector('.grade').cloneNode(true));
          b.addEventListener('click', function () { openCard(t); });
          box.appendChild(b);
        });
        board.appendChild(box);
      });
    });
  }

  function openCard(tile) {
    var copy = tile.cloneNode(true);
    copy.removeAttribute('tabindex'); copy.removeAttribute('role');
    dialog.lastElementChild.textContent = '';
    dialog.lastElementChild.appendChild(copy);
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute('open', '');
  }
  dialog.addEventListener('click', function (e) {
    if (e.target === dialog || e.target === dialog.firstElementChild) dialog.close();   // outside, or Close
  });

  function press(kind, value) {
    document.querySelectorAll('button[data-' + kind + ']').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset[kind] === value));
    });
  }
  function setView(v) {
    view = v;
    press('view', v);
    document.body.classList.toggle('list', v === 'list');
    document.getElementById('sections').hidden = document.querySelector('.jump').hidden = v === 'tiers';
    board.hidden = v !== 'tiers';
    // on one line a tile is a button that opens the whole card
    tiles.forEach(function (t) {
      if (v === 'list') { t.tabIndex = 0; t.setAttribute('role', 'button'); }
      else { t.removeAttribute('tabindex'); t.removeAttribute('role'); }
    });
    if (v === 'list' && !document.querySelector('.listhead')) {
      sections.forEach(function (sec) {
        var head = make('div', 'listhead');
        ['', 'Card', '', 'Grade', 'Win rate', 'IWD', 'ALSA', 'OH', 'GD', 'Play', 'Exp.', 'AI take']
          .forEach(function (h) { head.appendChild(make('span', '', h)); });
        sec.insertBefore(head, sec.querySelector('.grid'));
      });
    }
    if (v === 'tiers') drawTiers();
  }
  document.getElementById('sections').addEventListener('click', function (e) {
    if (view !== 'list') return;
    var t = e.target.closest('.tile');
    if (t) { e.preventDefault(); openCard(t); }
  });
  document.getElementById('sections').addEventListener('keydown', function (e) {
    if (view !== 'list' || (e.key !== 'Enter' && e.key !== ' ')) return;
    var t = e.target.closest('.tile');
    if (t) { e.preventDefault(); openCard(t); }
  });
  document.querySelectorAll('button[data-view]').forEach(function (b) {
    b.addEventListener('click', function () { remember('view', b.dataset.view); setView(b.dataset.view); });
  });
  document.querySelectorAll('button[data-rarity]').forEach(function (b) {
    b.addEventListener('click', function () { rarity = b.dataset.rarity; press('rarity', rarity); apply(true); });
  });
  document.getElementById('order').addEventListener('change', function (e) { sortCards(e.target.value); });

  var notes = document.getElementById('notes');
  function setQuiet(on) {
    document.body.classList.toggle('quiet', on);
    notes.textContent = on ? 'Show notes' : 'Hide notes';
    notes.setAttribute('aria-pressed', String(on));
  }
  notes.addEventListener('click', function () {
    var on = !document.body.classList.contains('quiet');
    remember('quiet', on ? '1' : '');
    setQuiet(on);
  });

  var timer;
  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () { apply(true); }, 60);
  });

  // "/" focuses the box; any letter typed outside a field starts a new search.
  document.addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey || cards.hidden || dialog.open) return;
    var el = e.target, tag = (el.tagName || '').toLowerCase();
    if (el === input && e.key === 'Escape') {
      input.value = '';
      apply(false);
      input.blur();
      return;
    }
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable) return;
    if (e.key === '/') {
      e.preventDefault();
      input.focus();
      input.select();
    } else if (e.key.length === 1 && /[a-z0-9]/i.test(e.key)) {
      input.focus();
      input.select();
    }
  });

  if (recall('quiet')) setQuiet(true);
  if (recall('view') === 'list' || recall('view') === 'tiers') setView(recall('view'));
  apply(false);
})();
