// Small helpers for every page. Pages work without this, except watching progress live.
(() => {
  const $ = (q, el = document) => el.querySelector(q);
  const all = (q, el = document) => [...el.querySelectorAll(q)];

  // Ask before anything is deleted.
  all('form[data-confirm]').forEach(f => f.addEventListener('submit', e => {
    if (!confirm(f.dataset.confirm)) e.preventDefault();
  }));
  // One press is enough.
  all('form[method=post]').forEach(f => f.addEventListener('submit', e => {
    setTimeout(() => { if (!e.defaultPrevented) all('button:not([type=button])', f).forEach(b => b.disabled = true); });
  }));
  addEventListener('pageshow', e => { if (e.persisted) location.reload(); });
  $('[data-focus]')?.focus();

  // A film being watched: update the bar, then show the result.
  const watch = $('[data-watch]');
  if (watch) {
    const bar = $('.bar i', watch), box = $('[role=progressbar]', watch), title = document.title;
    const look = async () => {
      try {
        const s = await (await fetch('/api/films/' + watch.dataset.watch)).json();
        if (!['waiting', 'running', 'stopping'].includes(s.status)) return location.reload();
        const pct = Math.floor(s.share * 100);
        bar.style.width = s.share * 100 + '%';
        box.setAttribute('aria-valuenow', pct);
        const text = $('[data-text]', watch);
        if (text.textContent !== s.text) text.textContent = s.text;
        $('[data-status]', watch).textContent = s.label;
        document.title = pct + '% ' + title;
      } catch {
        $('[data-text]', watch).textContent = "Can't reach Sportive Scout. Is its window still open?";
      }
      setTimeout(look, 1500);
    };
    setTimeout(look, 800);
  }
  // A question Claude is working on: say what it's doing, then show the answer.
  const asking = $('[data-asking]');
  if (asking) {
    const text = $('[data-text]', asking);
    const look = async () => {
      try {
        const s = await (await fetch('/api/ask/' + asking.dataset.asking)).json();
        if (!s.waiting) { location.hash = 'latest'; return location.reload(); }
        if (text.textContent !== s.text) text.textContent = s.text;
      } catch {
        text.textContent = "Can't reach Sportive Scout. Is its window still open?";
      }
      setTimeout(look, 1200);
    };
    setTimeout(look, 600);
  }
  // Enter sends a question, Shift+Enter starts a new line.
  $('.ask textarea')?.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    if (e.target.value.trim()) e.target.form.requestSubmit($('.send', e.target.form));
  });
  // The films list: refresh the labels of films being watched.
  const live = all('.status.running, .status.waiting, .status.stopping');
  if (live.length) setInterval(() => live.forEach(async el => {
    const s = await fetch('/api/films/' + el.dataset.film).then(r => r.json()).catch(() => null);
    if (!s) return;
    el.className = 'status ' + s.status;
    el.textContent = s.label + (s.status === 'running' ? ' ' + Math.floor(s.share * 100) + '%' : '');
  }), 3000);

  // Times on film open the film there, a few seconds early to see it build up.
  const dialog = $('dialog.player');
  if (dialog) {
    const video = $('video', dialog), still = $('img', dialog), note = $('p', dialog);
    let now = null;
    const fallback = () => {
      if (!now) return;
      still.src = `/films/${now.game}/still?t=${now.t}`;
      video.hidden = true; still.hidden = note.hidden = false;
    };
    video.addEventListener('error', fallback);
    video.addEventListener('loadedmetadata', () => {
      if (!video.videoWidth) return fallback();     // sound but no picture: can't show this kind
      video.currentTime = Math.max(0, now.t - 4);
      video.play().catch(() => {});
    });
    all('[data-play]').forEach(b => b.addEventListener('click', () => {
      now = { game: b.dataset.play, t: +b.dataset.t };
      video.hidden = false; still.hidden = note.hidden = true;
      video.src = `/films/${now.game}/video`;
      dialog.showModal();
    }));
    dialog.addEventListener('close', () => { now = null; video.pause(); video.removeAttribute('src'); video.load(); });
    dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
  }

  // The bench checklist remembers its ticks on this computer.
  const ticks = $('[data-ticks]');
  if (ticks) {
    const key = 'ticks:' + ticks.dataset.ticks;
    let saved = [];
    try { saved = JSON.parse(localStorage.getItem(key)) || []; } catch {}
    const boxes = all('input', ticks);
    boxes.forEach(b => b.checked = saved.includes(b.value));
    ticks.addEventListener('change', () =>
      localStorage.setItem(key, JSON.stringify(boxes.filter(b => b.checked).map(b => b.value))));
  }
})();
