'use strict';

const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector('meta[name="reels-token"]').content;
const WORDS_PER_SECOND = 3;
const STATUS = {
  drafting: 'Writing the script', review: 'Waiting for your approval',
  building: 'Being made', done: 'Finished', failed: 'Script failed',
};
let currentId = null;
let shownKey = null;
let editingId = null;  // a finished reel opened for changes

/** Builds an element. Text always goes in as text, never as HTML. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k in el) el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...children.filter((c) => c !== null && c !== undefined));
  return el;
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Reels-Token': TOKEN},
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach the app. Check that its window is still open.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

function showError(el, message) {
  el.textContent = message || '';
  el.hidden = !message;
}

// ---------- new reel ----------

$('form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = event.submitter || $('form').querySelector('button');
  button.disabled = true;
  showError($('form-error'));
  try {
    const job = await api('/api/jobs', {
      concept: $('concept').value, language: $('language').value,
      visuals: $('visuals').value,
    });
    $('concept').value = '';
    open(job);
    loadLibrary();
  } catch (e) {
    showError($('form-error'), e.message);
  } finally {
    button.disabled = false;
  }
});

async function loadIdeas(refresh = false) {
  let data;
  try {
    data = refresh ? await api('/api/ideas/refresh', {}) : await api('/api/ideas');
  } catch (e) {
    $('ideas').replaceChildren(h('p', {className: 'error'}, e.message));
    return;
  }
  $('refresh').disabled = data.loading;
  if (data.loading) {
    $('ideas').replaceChildren(h('p', {className: 'muted'}, 'Finding ideas…'));
    setTimeout(loadIdeas, 2500);
    return;
  }
  $('ideas').replaceChildren(
      ...(data.error ? [h('p', {className: 'error'}, data.error)] : []),
      ...data.ideas.map((idea) => h('button', {
        type: 'button', className: 'idea',
        onclick: () => {
          $('concept').value = `${idea.concept}. ${idea.hook}`;
          $('concept').focus();
          $('new').scrollIntoView({behavior: 'smooth'});
        },
      }, h('strong', {}, idea.concept),
      h('span', {className: 'muted'}, `${idea.domain}: ${idea.hook}`))));
}
$('refresh').addEventListener('click', () => loadIdeas(true));

// ---------- current reel ----------

function open(job) {
  currentId = job.id;
  shownKey = null;
  editingId = null;
  render(job);
  $('current').scrollIntoView({behavior: 'smooth'});
}

function render(job) {
  // Redraw only on a change of state, so edits in progress are never lost.
  const editing = job.status === 'done' && editingId === job.id;
  const key = [job.id, job.status, job.error, editing].join('|');
  if (key !== shownKey) {
    shownKey = key;
    $('current').hidden = false;
    const view = {drafting: working, building: working, review, done, failed}[job.status];
    $('current').replaceChildren(...(editing ? review : view)(job));
  }
  if (job.status === 'building' || job.status === 'drafting') {
    $('stage').textContent = job.stage;
    $('left').textContent = job.left ? timeLeft(job.left) : '';
    if (job.status === 'building') $('bar').value = job.progress;
  }
}

function timeLeft(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60));
  const text = minutes < 60 ? `${minutes} min` :
      `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  return `About ${text} left, going by earlier steps on this computer.`;
}

function working(job) {
  const bar = h('progress', {id: 'bar', max: 100, 'aria-label': 'Progress'});
  return [
    h('h2', {}, job.script ? job.script.title : job.concept),
    h('p', {id: 'stage'}, job.stage), bar,
    h('p', {id: 'left', className: 'muted'}),
    h('p', {className: 'muted'},
        'You can close this page, but keep the app window open and the laptop plugged in.'),
    h('button', {type: 'button', onclick: async (e) => {
      e.target.disabled = true;
      try { await api(`/api/jobs/${job.id}/stop`, {}); } catch { e.target.disabled = false; }
    }}, 'Stop'),
  ];
}

function failed(job) {
  return [
    h('h2', {}, job.concept), h('p', {className: 'error'}, job.error),
    h('button', {type: 'button', onclick: () => {
      $('concept').value = job.concept;
      $('language').value = job.language;
      $('visuals').value = job.visuals;
      $('concept').focus();
    }}, 'Try again'),
  ];
}

function review(job) {
  const script = job.script;
  const title = h('input', {type: 'text', value: script.title, maxLength: 120});
  const length = h('p', {className: 'muted'});
  const error = h('p', {className: 'error', role: 'alert', hidden: !job.error}, job.error || '');
  const scenes = script.scenes.map((s) => ({
    narration: h('textarea', {rows: 3, maxLength: 500, value: s.narration}),
    text: h('input', {type: 'text', maxLength: 80, value: s.on_screen_text}),
    spoken: s.spoken === undefined ? null :
        h('textarea', {rows: 3, maxLength: 500, value: s.spoken}),
    picture: h('textarea', {rows: 4, maxLength: 1500, value: s.picture}),
    motion: h('textarea', {rows: 2, maxLength: 500, value: s.motion}),
    type: h('select', {disabled: job.visuals !== 'mix'},
        h('option', {value: 'video'}, 'Video clip'), h('option', {value: 'image'}, 'Picture')),
    initial: s.visual_type,
  }));
  const measure = () => {
    const words = scenes.reduce(
        (n, s) => n + s.narration.value.split(/\s+/).filter(Boolean).length, 0);
    const seconds = Math.round(words / WORDS_PER_SECOND + scenes.length * 0.3 + 1);
    length.textContent = `About ${seconds} seconds (${words} words). A reel runs 60 to 90 seconds.`;
  };
  const checkClips = () => {
    if (job.visuals !== 'mix') return;
    const full = scenes.filter((s) => s.type.value === 'video').length >= 4;
    for (const s of scenes) {
      s.type.options[0].disabled = full && s.type.value !== 'video';
    }
  };
  for (const s of scenes) {
    s.type.value = s.initial;
    s.narration.addEventListener('input', measure);
    s.type.addEventListener('change', checkClips);
  }
  measure();
  checkClips();

  const button = h('button', {type: 'button', className: 'primary'}, 'Make reel');
  button.addEventListener('click', async () => {
    button.disabled = true;
    showError(error);
    try {
      const updated = await api(`/api/jobs/${job.id}/build`, {script: {
        ...script, title: title.value,
        scenes: scenes.map((s) => ({
          narration: s.narration.value, on_screen_text: s.text.value,
          visual_type: s.type.value, picture: s.picture.value, motion: s.motion.value,
          ...(s.spoken ? {spoken: s.spoken.value} : {}),
        })),
      }});
      open(updated);
      loadLibrary();
    } catch (e) {
      showError(error, e.message);
      button.disabled = false;
    }
  });

  return [
    h('h2', {}, 'Review the script'),
    h('label', {}, 'Title', title), length,
    ...scenes.map((s, i) => h('div', {className: 'scene'},
        h('div', {className: 'scene-head'}, h('h3', {}, `Scene ${i + 1}`),
            h('label', {}, 'Visual', s.type)),
        h('label', {}, s.spoken ? 'Captions' : 'Voiceover and captions', s.narration),
        s.spoken ? h('label', {}, 'Voiceover (change it to match the captions)', s.spoken) : null,
        h('label', {}, 'On-screen heading', s.text),
        h('details', {}, h('summary', {}, 'Picture and movement'),
            h('label', {}, 'What the picture shows', s.picture),
            h('label', {}, 'What moves (video clips only)', s.motion)))),
    job.sources.length ? h('details', {},
        h('summary', {}, 'Background reading given to the script model'),
        h('ul', {}, ...job.sources.filter((s) => s.url.startsWith('https://')).map(
            (s) => h('li', {}, h('a', {href: s.url, target: '_blank', rel: 'noopener noreferrer'},
                s.title))))) : null,
    error, h('div', {className: 'actions'}, button),
  ].filter(Boolean);
}

function done(job) {
  const src = `/media/${job.id}/reel.mp4`;
  return [
    h('h2', {}, job.script.title),
    h('div', {className: 'finished'},
        h('video', {src, controls: true, preload: 'metadata', poster: `/media/${job.id}/cover.jpg`}),
        h('div', {},
            h('p', {}, `${Math.round(job.seconds)} seconds`),
            ...job.warnings.map((w) => h('p', {className: 'error'}, w)),
            h('p', {className: 'muted'}, 'Saved in the app folder, under'),
            h('p', {className: 'path'}, `reels\\${job.folder}`),
            h('p', {}, job.script.caption),
            h('p', {className: 'muted'}, job.script.hashtags.join(' ')),
            h('a', {className: 'button-link', href: src, download: `${job.folder}.mp4`},
                'Download'),
            h('p', {}, h('button', {type: 'button', onclick: () => {
              editingId = job.id;
              render(job);
            }}, 'Edit and remake')),
            h('p', {className: 'muted'},
                'Saved as a new version. Scenes you leave unchanged are reused.'))),
  ];
}

// ---------- library ----------

async function loadLibrary() {
  let jobs;
  try {
    jobs = await api('/api/jobs');
  } catch {
    return [];
  }
  $('library').replaceChildren(...(jobs.length ? jobs.map((job) => h('button', {
    type: 'button', className: 'item', onclick: () => open(job),
  }, job.status === 'done' ? h('img', {src: `/media/${job.id}/cover.jpg`, alt: ''}) : null,
  h('span', {}, h('strong', {}, job.script ? job.script.title : job.concept),
      h('span', {className: 'muted'}, `${STATUS[job.status]}, ${job.created.slice(0, 10)}`)))) :
      [h('p', {className: 'muted'}, 'Finished reels appear here.')]));
  return jobs;
}

async function tick() {
  if (currentId) {
    try {
      const before = shownKey;
      const job = await api(`/api/jobs/${currentId}`);
      if (job.id === currentId) {
        render(job);
        if (shownKey !== before) loadLibrary();
      }
    } catch { /* the app may be restarting; the next tick tries again */ }
  }
  setTimeout(tick, 2000);
}

loadIdeas();
loadLibrary().then((jobs) => {
  const active = jobs.find((j) => ['building', 'drafting', 'review'].includes(j.status));
  if (active && !currentId) {
    currentId = active.id;
    render(active);
  }
});
tick();
