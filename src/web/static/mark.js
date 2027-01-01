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
