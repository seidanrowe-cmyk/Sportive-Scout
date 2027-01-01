// The Mark moments page: film controls and pressing a spot on the pitch.
// Without this the page is a plain form with typed times.
(() => {
  const $ = q => document.querySelector(q), all = q => [...document.querySelectorAll(q)];
  const form = $('#add'), video = $('.watch video');
  const clock = s => {
    s = Math.max(0, Math.round(s));
    return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
  };
  if (video) {
    $('[data-steps]').hidden = $('[data-now]').hidden = false;
    const broken = () => { video.hidden = true; $('[data-steps]').hidden = $('[data-now]').hidden = true; $('[data-noplay]').hidden = false; };
    video.addEventListener('error', broken);
    video.addEventListener('loadedmetadata', () => { if (!video.videoWidth) broken(); });
    all('[data-skip]').forEach(b => b.addEventListener('click', () => { video.currentTime += +b.dataset.skip; }));
    $('[data-speed]').addEventListener('change', e => { video.playbackRate = +e.target.value; });
    $('[data-now]').addEventListener('click', () => { video.pause(); form.elements.time.value = clock(video.currentTime); });
    all('[data-seek]').forEach(b => b.addEventListener('click', () => {
      video.currentTime = Math.max(0, +b.dataset.seek);
      video.scrollIntoView({ block: 'center' });
      video.play().catch(() => {});
    }));
  }
  // The stretches near a goal: press one to watch it, or play them one after another.
  const stretches = all('[data-stretch]'), list = $('[data-playlist]'), only = $('[data-setonly]');
  if (video && list) {
    const seenKey = 'seen:' + location.pathname, seen = new Set(JSON.parse(localStorage.getItem(seenKey) || '[]'));
    let now = null, running = false;
    const shown = () => stretches.filter(b => !b.parentElement.hidden);
    const label = () => { list.textContent = running ? 'Stop after this one' : seen.size ? 'Carry on from the next one' : 'Play them one after another'; };
    const stop = () => { now = null; running = false; label(); };
    const show = b => {
      now = b;
      stretches.forEach(x => x.classList.toggle('on', x === b));
      video.currentTime = +b.dataset.from;
      form.querySelector(`[name=team][value=${b.dataset.team}]`).checked = true;
      video.play().catch(() => {});
    };
    stretches.forEach(b => {
      b.classList.toggle('seen', seen.has(b.dataset.from));
      b.addEventListener('click', () => { show(b); video.scrollIntoView({ block: 'center' }); });
    });
    list.hidden = only.hidden = false;
    list.addEventListener('click', () => {
      if (running) { running = false; return label(); }
      const next = shown().find(b => !seen.has(b.dataset.from)) || shown()[0];
      running = true; label();
      if (next) { show(next); video.scrollIntoView({ block: 'center' }); }
    });
    only.querySelector('input').addEventListener('change', e => {
      stretches.forEach(b => { b.parentElement.hidden = e.target.checked && !b.parentElement.classList.contains('set'); });
    });
    video.addEventListener('timeupdate', () => {
      if (!now || video.paused || video.currentTime < +now.dataset.to) return;
      if (video.currentTime > +now.dataset.to + 3) return stop();        // the coach moved on by hand
      now.classList.add('seen'); seen.add(now.dataset.from);
      localStorage.setItem(seenKey, JSON.stringify([...seen]));
      const next = running && shown()[shown().indexOf(now) + 1];
      if (next) show(next); else { video.pause(); stop(); }
    });
    label();
  }
  // Only ask what fits the kind of moment.
  const fit = () => all('[data-for]').forEach(el => { el.hidden = !el.dataset.for.split(' ').includes(form.elements.type.value); });
  form.elements.type.addEventListener('change', fit);
  fit();
  // Press the pitch to say where it was.
  const pick = $('[data-spot]'), svg = pick.querySelector('svg');
  pick.hidden = false;
  svg.addEventListener('click', e => {
    const at = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const x = Math.min(105, Math.max(0, at.x)), y = Math.min(68, Math.max(0, at.y));
    let dot = svg.querySelector('.picked');
    if (!dot) {
      dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      dot.setAttribute('class', 'picked'); dot.setAttribute('r', 2);
      svg.append(dot);
    }
    dot.setAttribute('cx', x); dot.setAttribute('cy', y);
    form.elements.spot_x.value = (x / 1.05).toFixed(1);
    form.elements.spot_y.value = (y / 0.68).toFixed(1);
  });
})();
