/* MTG Card Reference — static site behaviour.
   Copied to /docs/assets/site.js by card-reference/build_site.py.
   No dependencies; degrades to a plain readable page if JS is off. */
(function () {
  'use strict';

  /* ---- keep the section links right under the top bar, however many rows it takes ---- */
  var bar = document.querySelector('.topbar');
  function fitBar() {
    document.documentElement.style.setProperty('--bar', bar.offsetHeight + 'px');
  }
  if (bar) {
    fitBar();
    if (window.ResizeObserver) new ResizeObserver(fitBar).observe(bar);
    else window.addEventListener('resize', fitBar);
  }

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

  /* ---- card filtering (set pages only) ---- */
  var input = document.getElementById('q');
  if (!input) return;

  var tiles = Array.prototype.slice.call(document.querySelectorAll('.tile'));
  var sections = Array.prototype.slice.call(document.querySelectorAll('.cardsection'));
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip[data-rarity]'));
  var counter = document.getElementById('count');
  var empty = document.querySelector('.empty');
  var total = tiles.length;
  var rarity = '';
  var savedY = null;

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

    for (var s = 0; s < sections.length; s++) {
      var sec = sections[s];
      var vis = sec.querySelectorAll('.tile:not([hidden])').length;
      sec.hidden = vis === 0;
      var n = sec.querySelector('h2 .n');
      if (n) n.textContent = vis === Number(sec.dataset.total) ? vis : vis + ' / ' + sec.dataset.total;
    }

    // While a search or rarity filter is on, the set header and format brief step
    // aside so the matching tiles are the first thing under the bar.
    document.body.classList.toggle('filtering', filtering);
    if (counter) {
      counter.textContent = filtering
        ? shown + ' / ' + total + ' cards' + (m && m.byText ? ' · text match' : '')
        : total + ' cards';
    }
    if (empty) empty.classList.toggle('show', shown === 0);

    // Jump-strip counts follow the filter too.
    document.querySelectorAll('.jump a[data-c]').forEach(function (a) {
      var sec2 = document.getElementById(a.getAttribute('href').slice(1));
      if (sec2) a.style.opacity = sec2.hidden ? '.35' : '';
    });

    if (filtering && fromQuery) window.scrollTo(0, 0);
    if (!filtering && savedY !== null) { window.scrollTo(0, savedY); savedY = null; }
  }

  var timer;
  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () { apply(true); }, 60);
  });

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      var val = chip.dataset.rarity;
      rarity = rarity === val ? '' : val;
      chips.forEach(function (c) {
        c.setAttribute('aria-pressed', String(c.dataset.rarity === rarity && rarity !== ''));
      });
      apply(true);
    });
  });

  // "/" focuses the box; any letter typed outside a field starts a new search.
  document.addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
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

  if (window.matchMedia && window.matchMedia('(max-width: 720px)').matches) input.placeholder = 'Card names, commas for several';
  apply(false);
})();
