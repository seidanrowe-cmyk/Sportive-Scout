// The "Add a film" page: pick the film, find kickoff and halftime on stills, add goals.
(() => {
  const form = document.querySelector('.film-form');
  const $ = q => form.querySelector(q), all = q => [...form.querySelectorAll(q)];
  const file = form.elements.file;
  let length = +form.dataset.length || 0;

  const clock = s => {
    s = Math.round(s);
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  };
  const seconds = text => text.split(':').reduce((t, p) => t * 60 + Number(p), 0);
  const getJson = async (url, options) => {
    try {
      const r = await fetch(url, options);
      const data = await r.json();
      return r.ok ? data : { problem: data.problem || 'That didn’t work. Try again.' };
    } catch { return { problem: "Can't reach Sportive Scout. Is its window still open?" }; }
  };
  const filmProblem = text => {
    const p = $('[data-film-problem]');
    p.textContent = text || ''; p.hidden = !text;
  };

  // ---- picking the film ----
  const picker = $('.picker'), picked = $('.picked'), list = $('[data-found]');
  async function use(path) {
    filmProblem('');
    document.getElementById('p-file')?.remove();
    picked.hidden = false; picker.hidden = true;
    $('[data-picked-name]').textContent = path.split(/[\\/]/).pop();
    $('[data-picked-info]').textContent = 'Checking that it opens…';
    const film = await getJson('/api/check?path=' + encodeURIComponent(path));
    if (film.problem) {
      file.value = ''; picked.hidden = true; picker.hidden = false; filmProblem(film.problem);
      if (!list.dataset.loaded) find();
      return;
    }
    file.value = film.path; length = film.length;
    $('[data-picked-info]').textContent = `${clock(film.length)} long, ${film.size}`
      + (film.in_drive ? '. It is in Google Drive, so it has to download as it plays, which is slower.' : '');
    setupScrub();
  }
  function row(name, side, under, act) {
    const li = document.createElement('li'), b = document.createElement('button');
    b.type = 'button';
    [['b', name], ['span', side], ['span', under]].forEach(([tag, text]) => {
      const el = document.createElement(tag); el.textContent = text; b.append(el);
    });
    b.addEventListener('click', act); li.append(b); return li;
  }
  const say = (ul, text) => { const li = document.createElement('li'); li.className = 'quiet'; li.textContent = text; ul.replaceChildren(li); };
  async function find() {
    list.dataset.loaded = 1;
    const videos = await getJson('/api/videos');
    list.setAttribute('aria-busy', 'false');
    if (videos.problem) return say(list, videos.problem);
    if (!videos.length) return say(list, 'No videos found in the usual folders. Use Browse to find the film.');
    list.replaceChildren(...videos.map(v => row(v.name, v.size, v.where, () => use(v.path))));
  }
  $('[data-change]').addEventListener('click', () => {
    picker.hidden = false; if (!list.dataset.loaded) find();
  });
  all('[data-open]').forEach(b => {
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => all('[data-panel]').forEach(p => {
      p.hidden = p.dataset.panel !== b.dataset.open || !p.hidden;
      const owner = $(`[data-open="${p.dataset.panel}"]`);
      owner.setAttribute('aria-expanded', String(!p.hidden));
      if (!p.hidden) p.querySelector('input').focus();
    }));
  });
  $('[data-browse]').addEventListener('click', async e => {
    e.target.disabled = true; e.target.textContent = 'Look for the file window…';
    const r = await getJson('/api/browse', { method: 'POST' });
    e.target.disabled = false; e.target.textContent = 'Browse for it';
    if (r.problem) filmProblem(r.problem); else if (r.path) use(r.path);
  });
  $('[data-use-paste]').addEventListener('click', () => use($('[data-paste]').value));
  // Enter in a helper box must not send the whole form.
  form.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.target.tagName !== 'INPUT') return;
    if (e.target.matches('[data-paste]')) { e.preventDefault(); use(e.target.value); }
    else if (e.target.matches('[data-drive-link]')) { e.preventDefault(); drive(); }
    else if (!e.target.matches('[type=radio],[type=checkbox]')) e.preventDefault();
  });

  // ---- Google Drive and short clips ----
  async function drive(link) {
    const box = $('[data-drive-list]'), text = $('[data-drive-text]'), bar = $('[data-drive-bar]');
    filmProblem(''); box.hidden = true; text.textContent = 'Asking Google Drive…';
    const body = new FormData(); body.append('link', link || $('[data-drive-link]').value);
    const r = await getJson('/api/drive', { method: 'POST', body });
    if (r.problem) { text.textContent = ''; return filmProblem(r.problem); }
    if (r.videos) {
      text.textContent = 'Which video in the folder?'; box.hidden = false;
      return box.replaceChildren(...r.videos.map(v => row(v.name, '', '', () =>
        drive('https://drive.google.com/file/d/' + v.id + '/view'))));
    }
    bar.hidden = false;
    for (;;) {
      const s = await getJson('/api/drive/' + r.download);
      if (s.problem || ['failed', 'stopped'].includes(s.status)) {
        bar.hidden = true; text.textContent = ''; return filmProblem(s.problem || s.text);
      }
      bar.firstElementChild.style.width = (s.share || 0) * 100 + '%';
      text.textContent = s.share ? 'Downloaded ' + s.text : 'Starting the download…';
      if (s.status === 'done') { text.textContent = ''; bar.hidden = true; return use(s.path); }
      await new Promise(go => setTimeout(go, 1000));
    }
  }
  $('[data-drive]').addEventListener('click', () => drive());
  $('[data-clip]').addEventListener('change', e => {
    const clip = e.target.files[0]; if (!clip) return;
    filmProblem('');
    if (clip.size > 2 ** 30) return filmProblem('That one is over 1 GB. Pick it from the list or with Browse instead: it opens right away.');
    const bar = $('[data-upload-bar]'), body = new FormData(), send = new XMLHttpRequest();
    body.append('clip', clip); bar.hidden = false;
    send.upload.onprogress = p => bar.firstElementChild.style.width = p.loaded / p.total * 100 + '%';
    send.onload = () => {
      bar.hidden = true;
      let r = {}; try { r = JSON.parse(send.responseText); } catch {}
      r.path ? use(r.path) : filmProblem(r.problem || 'The upload didn’t work. Try again.');
    };
    send.onerror = () => { bar.hidden = true; filmProblem('The upload stopped. Try again.'); };
    send.open('POST', '/api/upload'); send.send(body);
  });

  // ---- finding kickoff and halftime on stills ----
  const slider = $('[data-slider]'), frame = $('[data-frame]'), clockText = $('[data-clock]');
  let timer, loading = false, wanted = null;
  function show() {                     // one still at a time, always ending on the newest
    if (loading) return;
    loading = true;
    const at = wanted; wanted = null;
    const done = () => { loading = false; if (wanted !== null) show(); };
    frame.onload = frame.onerror = done;
    frame.src = `/api/still?path=${encodeURIComponent(file.value)}&t=${at}`;
  }
  function go(t) {
    slider.value = Math.max(0, Math.min(length - 1, t));
    clockText.textContent = clock(+slider.value);
    slider.setAttribute('aria-valuetext', clock(+slider.value));
    clearTimeout(timer);
    timer = setTimeout(() => { wanted = +slider.value; show(); }, 120);
  }
  function setupScrub() {
    if (!file.value || !length) return;
    $('.scrub').hidden = false; all('[data-set]').forEach(b => b.hidden = false);
    slider.max = Math.max(1, Math.floor(length) - 1);
    go(seconds(form.elements.kickoff_time.value || '0') || 0);
  }
  slider.addEventListener('input', () => go(+slider.value));
  all('[data-step]').forEach(b => b.addEventListener('click', () => go(+slider.value + +b.dataset.step)));
  all('[data-set]').forEach(b => b.addEventListener('click', () => {
    form.elements[b.dataset.set].value = clock(+slider.value);
    b.textContent = 'Set to ' + clock(+slider.value);
    setTimeout(() => b.textContent = 'Set to this picture', 1500);
  }));

  // ---- teams and goals ----
  const named = () => {
    const a = form.elements.team.value || 'First team', b = form.elements.other.value || 'Other team';
    $('[data-team-name]').textContent = form.elements.team.value || 'the first team';
    all('[data-name=team]').forEach(o => o.textContent = a); all('[data-name=other]').forEach(o => o.textContent = b);
  };
  form.elements.team.addEventListener('input', named); form.elements.other.addEventListener('input', named);
  all('[name=mine]').forEach(r => r.addEventListener('change', () =>
    $('[data-mine-label]').textContent = form.elements.mine.value === 'no' ? 'Team to scout' : 'Your team'));
  $('[data-add-goal]').addEventListener('click', () => {
    $('[data-goals]').append($('[data-goal-template]').content.cloneNode(true)); named();
    const last = all('[name=goal_time]').pop();
    if (length && +slider.value > 0 && file.value) last.value = clock(+slider.value);
    last.focus();
  });
  form.addEventListener('click', e => { if (e.target.matches('[data-remove]')) e.target.closest('.goal-row').remove(); });

  // A message goes away once its box is changed.
  form.addEventListener('input', e => {
    document.getElementById('p-' + e.target.name)?.remove();
    if (e.target.name.startsWith('goal_')) document.getElementById('p-goals')?.remove();
  });

  // Changing a saved film: ask how long it is, so the slider works there too.
  if (!file.value) find();
  else if (length) setupScrub();
  else getJson('/api/check?path=' + encodeURIComponent(file.value)).then(film => {
    if (film.problem) return filmProblem(film.problem);
    length = film.length; setupScrub();
  });
})();
