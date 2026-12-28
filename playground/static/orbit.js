import {draw, planet} from './map.js';

const $ = id => document.getElementById(id);
const query = $('query');
const k = $('k');
const method = $('method');
const mode = $('mode');
const notice = $('notice');
let approximate = false;
let generation = 0;
let worlds, initial;

function select(id) {
  const w = worlds[id];
  query.value = [w.name,w.group,w.text].join(' ');
  search();
}

function render(data) {
  draw(worlds, data.scores, data.hits, select);
  $('count').textContent = worlds.length+' vectors · '+data.dims+'D';
  $('results').replaceChildren(...data.hits.map(({id,distance}, rank) => {
    const w = worlds[id];
    const hit = document.createElement('button');
    hit.className = 'hit';
    hit.title = w.text;
    const label = document.createElement('b');
    label.textContent = w.name;
    const score = document.createElement('small');
    score.textContent = (1-distance).toFixed(4);
    const bar = document.createElement('i');
    bar.style.width = Math.max(0,100*(1-distance))+'%';
    label.append(bar);
    hit.append(String(rank+1),planet(w,id),label,score);
    hit.onclick = () => select(id);
    return hit;
  }));
  $('stats').textContent = data.dims+'D · '+data.milliseconds.toFixed(3)+' ms';
  $('tokens').replaceChildren(...data.tokens.map(text => {
    const token = document.createElement('span');
    token.textContent = text;
    return token;
  }));
  const peak = Math.max(...data.vector.map(Math.abs),1e-10);
  $('vector').replaceChildren(...data.vector.map(value => {
    const bar = document.createElement('i');
    bar.title = value.toFixed(4);
    bar.style.height = Math.abs(value)/peak*100+'%';
    if (value<0) bar.style.background = '#f66a51';
    return bar;
  }));
}

async function search() {
  const current = ++generation;
  notice.textContent = 'Searching…';
  try {
    const response = await fetch('/explore?mode='+encodeURIComponent(mode.value), {
      method:'POST', headers:{'Content-Type':'application/json','X-Orbit':'1'},
      body:JSON.stringify({worlds, query:query.value, k:Number(k.value), approximate})
    });
    if (!response.ok) throw Error();
    const data = await response.json();
    if (current !== generation) return;
    render(data);
    notice.textContent = data.hits.every(row => row.distance === 1)
      ? 'No overlap. Try another word or add a world.' : '';
  } catch {
    if (current === generation) notice.textContent = 'Search failed. Check your query and provider.';
  }
}

$('search').onsubmit = e => { e.preventDefault(); search(); };
for (const button of $('examples').children) {
  button.onclick = () => { query.value = button.textContent; search(); };
}
k.oninput = () => { $('kLabel').textContent = k.value; };
k.onchange = search;
method.onclick = e => {
  if (e.target.tagName !== 'BUTTON') return;
  approximate = e.target.textContent === 'HNSW';
  for (const button of method.children) button.ariaPressed = String(button === e.target);
  search();
};
mode.onchange = () => {
  if (mode.value !== 'Offline' && !confirm('Send the full atlas and each query to '+mode.value+
    ' on every search or setting change? Provider charges may apply.')) mode.value = 'Offline';
  search();
};

async function start() {
  const data = await (await fetch('/worlds')).json();
  initial = data.worlds;
  worlds = initial.slice();
  for (const name of data.modes.slice(1)) mode.add(new Option(name));
  await search();
}
start().catch(() => { notice.textContent = 'Atlas unavailable. Reload to try again.'; });
