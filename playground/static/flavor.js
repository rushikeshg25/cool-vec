const $ = id => document.getElementById(id);
const flavors = ['Heat', 'Sweetness', 'Tang', 'Crunch'];
const icons = ['heat', 'sweet', 'tang', 'crunch'];
const initial = [7, 4, 3, 8];
const rules = {
  euclidean: {
    name: 'Euclidean distance', label: 'Distance', column: 'Gap',
    hint: 'Smaller gaps give a shorter distance. Zero is a perfect match.',
    explain: 'Subtract each pair of ratings, square the differences, add them and take the square root. A large gap counts more than a small one.',
    score: d => d.toFixed(2),
  },
  manhattan: {
    name: 'Manhattan distance', label: 'Distance', column: 'Gap',
    hint: 'Each point of difference counts once. Manhattan uses an exact scan only.',
    explain: 'Add the four absolute gaps. A gap of four counts the same as four gaps of one.',
    score: d => String(d),
  },
  weighted: {
    name: 'Weighted Euclidean', label: 'Distance', column: 'Weight × gap²',
    hint: 'Adjust importance below. Each weight multiplies a squared gap before the exact scan ranks dishes.',
    explain: 'Multiply each squared gap by its importance. Add these values and take the square root. Zero ignores a flavor.',
    score: d => d.toFixed(2),
  },
  hamming: {
    name: 'Hamming distance', label: 'Mismatches', column: 'Different?',
    hint: 'A rating of 5 or more switches a flavor on. Each switch that differs costs one point.',
    explain: 'Read the ratings as switches. Count the places where one side is on and the other is off.',
    score: d => String(d),
  },
  jaccard: {
    name: 'Jaccard distance', label: 'Distance', column: 'Different?',
    hint: 'Compare the flavors switched on by either side. Shared zeros have no effect.',
    explain: 'Count different switches and divide by the number on in either vector. Two empty sets match exactly.',
    score: d => d.toFixed(3),
  },
  cosine: {
    name: 'Cosine similarity', label: 'Cosine', column: 'Product',
    hint: 'Higher is better. Matching proportions score 1, even at different intensities.',
    explain: 'Multiply each pair and add the products. Divide by the lengths of the two vectors to compare their directions. Doubling all four preferences leaves the direction unchanged.',
    score: d => (1 - d).toFixed(3),
  },
  dot: {
    name: 'Dot product', label: 'Dot product', column: 'Product',
    hint: 'Higher is better. High ratings on both sides boost the score.',
    explain: 'Multiply each pair of ratings and add the products. A dish can score higher by being more intense than your target. A zero preference contributes nothing.',
    score: d => String(-d),
  },
};
const defaultWeights = [1, 1, 1, 3];
let weights = defaultWeights.slice();
const detail = $('detail');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let vector = initial.slice();
let metric = 'euclidean';
let ranked = [];
let selected = null;
let expanded = false;
let challenge = false;
let pending, timer, experiment;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function request(url, signal, extras = {}) {
  const response = await fetch(url, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-Orbit': '1'},
    body: JSON.stringify({vector, metric, weights, ...extras}), signal,
  });
  if (!response.ok) throw new Error('Search unavailable');
  return response.json();
}

const sliders = flavors.map((name, i) => {
  const row = element('div', undefined, 'slider');
  row.dataset.i = i;
  row.innerHTML = `
    <label for="slider${i}">
      <svg class="icon" aria-hidden="true"><use href="#${icons[i]}"/></svg>
      ${name} <output aria-hidden="true"></output><small aria-hidden="true">/10</small>
    </label>
    <input type="range" id="slider${i}" min="0" max="10" step="1">`;
  const input = row.querySelector('input');
  input.oninput = () => {
    vector[i] = Number(input.value);
    update(65);
  };
  $('sliders').append(row);
  return input;
});

const importance = flavors.map((name, i) => {
  const label = element('label', name);
  label.dataset.i = i;
  const input = element('input');
  input.type = 'range';
  input.min = 0;
  input.max = 5;
  input.setAttribute('aria-label', name + ' importance');
  const value = element('output');
  input.oninput = () => {
    weights[i] = Number(input.value);
    update(65);
  };
  label.append(value, input);
  $('weights').append(label);
  return {input, value};
});

const binaryRule = () => metric === 'hamming' || metric === 'jaccard';
const bits = () => vector.map(n => Number(n >= 5));

function drawVector() {
  $('bit-strip').hidden = !binaryRule();
  if (binaryRule()) {
    $('switches').replaceChildren(...bits().map((bit, i) => {
      const tag = element('span', flavors[i] + ' ' + bit);
      tag.dataset.i = i;
      tag.className = bit ? 'on' : '';
      return tag;
    }));
  }
  $('importance').hidden = metric !== 'weighted';
  importance.forEach(({input, value}, i) => {
    input.value = weights[i];
    value.value = '×' + weights[i];
  });
  const digits = vector.map((value, i) => {
    const slider = sliders[i];
    slider.value = value;
    slider.style.setProperty('--fill', value * 10 + '%');
    slider.setAttribute('aria-valuetext', value + ' out of 10');
    slider.parentNode.querySelector('output').value = value;
    const number = element('b', value);
    number.dataset.i = i;
    number.title = flavors[i];
    return number;
  });
  $('numbers').replaceChildren('[', ...digits, ']');
}

function busy(state) {
  $('selection').setAttribute('aria-busy', String(state));
  $('results').setAttribute('aria-busy', String(state));
  $('results').inert = state;
  $('scores').disabled = $('math').disabled = $('expand').disabled = state;
  $('compare').hidden = binaryRule() || ['manhattan', 'weighted'].includes(metric);
  $('compare').disabled = state || $('compare').hidden;
}

function update(delay = 0) {
  clearTimeout(timer);
  pending?.abort();
  if (metric !== 'weighted' && !weights.some(Boolean)) weights = defaultWeights.slice();
  drawVector();
  busy(true);
  $('error').hidden = $('retry').hidden = true;
  $('ranking-caption').textContent = rules[metric].hint;
  if (metric === 'weighted' && !weights.some(Boolean)) {
    showError('Raise at least one importance setting so the dishes can be compared.', false);
    return;
  }
  if (metric === 'cosine' && !vector.some(Boolean)) {
    showError('Cosine needs a direction. Raise any slider above zero or choose Euclidean distance.', false);
    return;
  }
  const controller = new AbortController();
  pending = controller;
  timer = setTimeout(async () => {
    try {
      const hits = await request('/flavors', controller.signal);
      if (controller.signal.aborted) return;
      ranked = hits;
      busy(false);
      choose(0);
      $('status').textContent = $('badge').textContent + '. ' + ranked[0].name + '. ' + $('reason').textContent;
    } catch {
      if (!controller.signal.aborted) showError('Could not reach Slate Vec DB. Check the local server and retry.', true);
    }
  }, delay);
}

function showError(message, retry) {
  ranked = [];
  selected = null;
  $('dish').textContent = 'No ranking yet';
  $('reason').textContent = message;
  $('error').textContent = retry ? 'The menu could not load.' : '';
  $('status').textContent = message;
  $('error').hidden = !retry;
  $('retry').hidden = !retry;
  $('selection').setAttribute('aria-busy', 'false');
  $('results').setAttribute('aria-busy', 'false');
  for (const id of ['results', 'breakdown', 'score', 'label']) $(id).replaceChildren();
  $('expand').hidden = $('badge').hidden = $('cover').hidden = true;
}

function photo(node, id) {
  node.style.setProperty('--x', (id % 3) * 50 + '%');
  node.style.setProperty('--y', Math.floor(id / 3) * 100 / 3 + '%');
}

function reason(hit, differences) {
  if (binaryRule()) {
    const different = flavors.filter((_, i) => bits()[i] !== hit.bits[i]);
    return different.length ? 'Ratings of 5 or more count as on. These switches differ here — ' +
      different.join(', ') + '.' : 'All four switches match. Ratings of 5 or more count as on.';
  }
  if (metric === 'cosine') {
    return hit.distance < 1e-10 ? 'The four ratings are in the same proportions as yours.'
      : 'Cosine compares the balance of flavors. Intensities can differ even when the score is close to 1.';
  }
  if (metric === 'dot') {
    const products = hit.vector.map((v, i) => v * vector[i]);
    const max = Math.max(...products);
    if (!vector.some(Boolean)) return 'Your four zeros give every dish a score of zero. Raise a slider to break the tie.';
    if (!max) return 'There are no flavors with positive ratings on both sides. All four products are zero.';
    const i = products.indexOf(max);
    return flavors[i] + ' contributes the most here. Your ' + vector[i] + ' times the dish’s ' +
      hit.vector[i] + ' adds ' + max + ' points.';
  }
  if (metric === 'weighted') {
    const parts = differences.map((d, i) => d*d*weights[i]);
    const largest = Math.max(...parts);
    if (!largest) return 'All the flavors you gave weight to match your settings.';
    const i = parts.indexOf(largest);
    return flavors[i] + ' contributes the most here. Its weight of ' + weights[i] +
      ' adds ' + largest + ' to the squared distance.';
  }
  const words = ['hotter', 'sweeter', 'tangier', 'crunchier'];
  const equal = differences.filter(d => !d).length;
  if (equal === 4) return 'All four ratings match your settings. The distance between these two vectors is zero.';
  const main = Math.max(...differences.map(Math.abs));
  const i = differences.findIndex(d => Math.abs(d) === main);
  const points = main === 1 ? '1 point' : main + ' points';
  const gap = differences[i] > 0 ? points + ' ' + words[i] : points + ' lower in ' + flavors[i].toLowerCase();
  if (equal === 2) {
    const same = flavors.filter((_, i) => !differences[i]);
    const rest = flavors.filter((_, i) => differences[i]);
    if (differences.filter(Boolean).every(d => d === differences[i])) {
      return same[0] + ' and ' + same[1].toLowerCase() + ' match. ' + rest[0] + ' and ' +
        rest[1].toLowerCase() + ' are each ' + points + (differences[i] > 0 ? ' higher.' : ' lower.');
    }
  }
  return equal === 3 ? 'Three ratings match. This dish is ' + gap + ' than you asked for.'
    : 'The biggest gap is ' + flavors[i].toLowerCase() + '. This dish is ' + gap + ' than your target.';
}

function choose(index) {
  const hit = ranked[index];
  const rule = rules[metric];
  const changed = selected?.id !== hit.id;
  selected = hit;
  const differences = hit.vector.map((v, i) => v - vector[i]);
  $('dish').textContent = hit.name;
  $('badge').hidden = $('cover').hidden = false;
  const tied = ranked[index - 1]?.rank === hit.rank || ranked[index + 1]?.rank === hit.rank;
  if (hit.rank === 1) {
    $('badge').textContent = tied ? 'Tied for first' : 'Top match';
  } else {
    $('badge').textContent = tied ? 'Tied at #' + hit.rank : 'Rank ' + hit.rank + ' of 12';
  }
  photo($('cover'), hit.id);
  if (changed && !reducedMotion.matches) {
    $('cover').animate([{opacity: 0.5, scale: 1.05}, {opacity: 1, scale: 1}], {duration: 230});
  }
  $('reason').textContent = reason(hit, differences);
  $('column').textContent = rule.column;
  $('breakdown').replaceChildren(...flavors.map((name, i) => {
    const row = element('tr');
    row.dataset.i = i;
    const gap = Math.abs(differences[i]);
    let last = rule.column === 'Gap'
      ? element('td', gap || '✓ 0', !gap ? 'same' : '')
      : element('td', vector[i] * hit.vector[i]);
    if (metric === 'weighted') last = element('td', weights[i] * gap * gap);
    const left = binaryRule() ? bits()[i] : vector[i];
    const right = binaryRule() ? hit.bits[i] : hit.vector[i];
    if (binaryRule()) last = element('td', left === right ? 'No' : 'Yes', left === right ? 'same' : '');
    row.append(element('td', name), element('td', left), element('td', right), last);
    return row;
  }));
  $('label').textContent = rule.label;
  $('score').textContent = rule.score(hit.distance);
  drawMenu();
}

function drawMenu() {
  const rule = rules[metric];
  $('results').replaceChildren(...ranked.slice(0, expanded ? 12 : 6).map((hit, i) => {
    const tile = element('button', undefined, 'tile');
    tile.setAttribute('aria-pressed', String(hit.id === selected.id));
    const image = element('span', undefined, 'photo');
    photo(image, hit.id);
    const frame = element('span', undefined, 'thumb');
    frame.append(image, element('span', '#' + hit.rank, 'rank'));
    tile.append(frame, element('b', hit.name),
      element('small', rule.label + ' ' + rule.score(hit.distance)));
    tile.onclick = () => {
      choose(i);
      const target = document.querySelector('.feature');
      if (target.getBoundingClientRect().top < 0) {
        target.scrollIntoView({behavior: reducedMotion.matches ? 'instant' : 'smooth', block: 'start'});
      }
      $('results').children[i].focus({preventScroll: true});
      $('status').textContent = hit.name + '. ' + $('reason').textContent;
    };
    return tile;
  }));
  $('expand').hidden = false;
  $('expand').setAttribute('aria-expanded', String(expanded));
  $('expand').textContent = expanded ? 'Show top 6' : 'Show all 12 dishes';
}

function openTemplate(id) {
  $('content').replaceChildren($(id).content.cloneNode(true));
  $('content').querySelector('h2').id = 'detail-title';
  detail.showModal();
}

function showMath() {
  const rule = rules[metric];
  const dish = selected.vector;
  const products = dish.map((v, i) => v * vector[i]);
  const dot = products.reduce((sum, v) => sum + v, 0);
  const gaps = dish.map((v, i) => Math.abs(v - vector[i]));
  const squares = gaps.reduce((sum, v) => sum + v * v, 0);
  const length = v => '√' + v.reduce((sum, x) => sum + x*x, 0);
  let work = products.join(' + ') + ' = ' + dot;
  if (metric === 'euclidean') {
    work = '√(' + gaps.map(v => v + '²').join(' + ') + ')\n= √' + squares + ' ≈ ' + rule.score(selected.distance);
  } else if (metric === 'weighted') {
    work = '√(' + gaps.map((v, i) => weights[i] + '×' + v + '²').join(' + ') + ') ≈ ' + rule.score(selected.distance);
  } else if (metric === 'manhattan') {
    work = gaps.join(' + ') + ' = ' + rule.score(selected.distance);
  } else if (metric === 'cosine') {
    work += '\n' + dot + ' ÷ (' + length(vector) + ' × ' + length(dish) + ') ≈ ' + rule.score(selected.distance);
  }
  if (binaryRule()) {
    const left = bits();
    const diff = left.filter((value, i) => value !== selected.bits[i]).length;
    const union = left.filter((value, i) => value || selected.bits[i]).length;
    work = 'You  ' + left.join(' ') + '\nDish  ' + selected.bits.join(' ') + '\n';
    work += metric === 'hamming' ? 'Different switches = ' + diff
      : union ? diff + ' ÷ ' + union + ' ≈ ' + rule.score(selected.distance) : 'Both empty = 0';
  }
  const title = element('h2', rule.name);
  title.id = 'detail-title';
  const fill = element('button', 'Set sliders to this dish', 'primary');
  fill.onclick = () => {
    vector = dish.slice();
    detail.close();
    update();
    sliders[0].focus();
  };
  $('content').replaceChildren(title, element('p', rule.explain), element('h3', selected.name),
    element('div', 'You  [' + vector.join(', ') + ']\nDish  [' + dish.join(', ') + ']\n\n' + work, 'equation'),
    element('p', rule.hint), fill);
  detail.showModal();
}

function drawSizes(graph) {
  const raw = graph.raw_bytes;
  const compressed = graph.code_bytes + graph.book_bytes;
  const bar = (label, size) => {
    const row = element('div', label + ' · ' + size.toLocaleString() + ' bytes');
    const strip = element('span');
    strip.style.width = (100 * size / Math.max(raw, compressed)) + '%';
    row.append(strip);
    return row;
  };
  $('sizes').replaceChildren(bar('Original floats', raw), bar('Codes + codebooks', compressed));
}

async function runComparison() {
  experiment?.abort();
  const controller = new AbortController();
  experiment = controller;
  const strategy = $('strategy').value;
  const ivf = strategy === 'ivf_flat';
  const pq = strategy === 'pq';
  const rerank = $('rerank').checked ? 8 : 1;
  $('compression').hidden = !pq;
  $('sizes').replaceChildren();
  const method = $('strategy').selectedOptions[0].textContent;
  const nprobe = Number($('probe').value);
  $('method-name').textContent = method;
  $('method-note').textContent = ivf
    ? 'Checks nearby clusters, then scores their original recipes.'
    : 'Follows links between similar vectors. It can miss a match.';
  if (pq) $('method-note').textContent = 'Uses two bytes per recipe to pick candidates, then checks their real scores.';
  $('clusters').hidden = !ivf;
  $('probe-count').textContent = nprobe + ' of 12';
  $('coverage').textContent = '';
  const variations = $('variations').checked;
  const examples = {euclidean: [7, 4, 8, 2], cosine: [7, 8, 1, 2], dot: [7, 2, 3, 2]};
  const query = challenge ? examples[metric] : vector;
  $('fixed').textContent = 'Both use ' + rules[metric].name.toLowerCase() +
    ' with ' + (challenge ? 'an example vector' : 'your vector') + ' [' + query.join(', ') + '].';
  $('challenge').textContent = challenge ? 'Back to my vector' : 'Try a harder example';
  const breadth = variations && $('wider').checked ? 50 : 5;
  $('wider-label').hidden = !variations || ivf || pq;
  $('sample').textContent = variations
    ? 'Each dish has 100 numbered variations.' + (ivf || pq ? '' : ' HNSW keeps a candidate list of size ' + breadth + '.')
    : 'Both methods search the same 12 dishes. Try more recipes to see how the shortcut behaves.';
  for (const path of ['exact', 'graph']) {
    $(path + '-time').textContent = '…';
    $(path + '-list').replaceChildren();
  }
  $('agreement').textContent = 'Building a temporary index and running both searches…';
  try {
    const result = await request('/compare', controller.signal, {variations, breadth, vector: query, strategy, nprobe, rerank});
    if (controller.signal.aborted) return;
    if (pq) drawSizes(result.graph);
    if (ivf) {
      const {probed, lists, candidates} = result.graph;
      $('coverage').textContent = 'Checked ' + candidates + ' of ' + result.count + ' recipes in ' +
        probed + ' of ' + lists + ' clusters.' + (probed > nprobe ? ' Extra clusters filled the top five.' : '');
    }
    const names = new Map(ranked.map(r => [r.id, r.name]));
    for (const path of ['exact', 'graph']) {
      const other = path === 'exact' ? result.graph : result.exact;
      $(path + '-time').textContent = result[path].ms.toFixed(3) + ' ms';
      $(path + '-list').replaceChildren(...result[path].hits.map(({id}) => {
        const shared = other.hits.some(row => row.id === id);
        const name = variations ? names.get(Math.floor(id/100)) + ' #' + (id%100+1) : names.get(id);
        if (result.tied.includes(id)) return element('li', name + ' (tied)');
        return element('li', name + (shared ? '' : ' (different)'), shared ? '' : 'miss');
      }));
    }
    let explanation;
    if (result.shared === 5) {
      explanation = 'Both found the same set this time.';
    } else if (result.shared + result.tied.length / 2 === 5) {
      explanation = 'Both found equally good results. The different choices have tied scores.';
    } else {
      explanation = method + ' missed a better match. ';
      if (result.tied.length) explanation += 'Tied choices count as equally good. ';
      if (ivf && nprobe < 12) explanation += 'Try checking more clusters.';
      if (pq && rerank === 1) explanation += 'Try rechecking more recipes.';
      if (!ivf && !pq && variations && breadth === 5) explanation += 'Try widening the graph search.';
    }
    $('agreement').textContent = result.shared + ' of 5 results in common. ' + explanation.trim();
  } catch {
    if (!controller.signal.aborted) $('agreement').textContent = 'Comparison failed. Check the local server and try again.';
  }
}

async function showWinners() {
  experiment?.abort();
  if (!detail.open) openTemplate('scorecard');
  const list = $('winners');
  const menu = ranked;
  const controller = new AbortController();
  experiment = controller;
  $('preferences').textContent = 'Your vector [' + vector.join(', ') + ']';
  list.textContent = 'Checking the menu…';
  $('example-scores').hidden = vector.join() === '4,4,3,8';
  $('example-scores').onclick = () => {
    vector = [4, 4, 3, 8];
    update();
    showWinners();
  };
  try {
    const best = await request('/winners', controller.signal);
    if (controller.signal.aborted) return;
    list.replaceChildren();
    for (const [key, rule] of Object.entries(rules)) {
      if (!best[key]) {
        list.append(element('p', rule.name + ' needs a nonzero vector.'));
        continue;
      }
      const hits = best[key];
      const dish = menu.find(hit => hit.id === hits[0].id);
      const button = element('button', undefined, 'winner');
      const thumb = element('span', undefined, 'thumb');
      const image = element('span', undefined, 'photo');
      photo(image, dish.id);
      thumb.append(image);
      const caption = element('span', rule.name);
      caption.append(element('b', dish.name + (hits.length > 1 ? ' +' + (hits.length - 1) + ' tied' : '')));
      button.append(thumb, caption, element('strong', rule.score(hits[0].distance)));
      button.onclick = () => {
        metric = $('metric').value = key;
        detail.close();
        update();
      };
      list.append(button);
    }
  } catch {
    if (!controller.signal.aborted) list.textContent = 'Could not load scores. Close and try again.';
  }
}

$('scores').onclick = showWinners;
$('guide').onclick = () => {
  openTemplate('explain');
  $('example').textContent = 'Your vector is [' + vector.join(', ') + '].\n' +
    flavors.map((name, i) => name + ' ' + vector[i]).join('  ·  ');
};
$('math').onclick = showMath;
$('compare').onclick = () => {
  openTemplate('searches');
  challenge = false;
  $('strategy').querySelector('[value="ivf_flat"]').disabled = metric === 'dot';
  $('strategy').querySelector('[value="pq"]').disabled = metric === 'dot';
  $('strategy').onchange = () => {
    if ($('strategy').value !== 'hnsw') $('variations').checked = true;
    runComparison();
  };
  $('rerank').onchange = runComparison;
  $('probe').onchange = runComparison;
  $('probe').oninput = () => { $('probe-count').textContent = $('probe').value + ' of 12'; };
  $('challenge').onclick = () => {
    challenge = !challenge;
    $('variations').checked = challenge;
    $('wider').checked = false;
    runComparison();
  };
  $('variations').onchange = () => {
    if (!$('variations').checked) challenge = false;
    runComparison();
  };
  $('wider').onchange = runComparison;
  runComparison();
};
detail.querySelector('.close').onclick = () => detail.close();
detail.onclose = () => experiment?.abort();
$('metric').onchange = event => {
  metric = event.target.value;
  update();
};
$('expand').onclick = () => {
  expanded = !expanded;
  if (!expanded && ranked.indexOf(selected) >= 6) choose(0);
  else drawMenu();
};
$('restart').onclick = () => {
  metric = $('metric').value = 'euclidean';
  vector = initial.slice();
  weights = defaultWeights.slice();
  update();
};
$('shuffle').onclick = () => {
  vector = initial.map(() => Math.floor(Math.random() * 11));
  if (!vector.some(Boolean)) vector[0] = 1;
  update();
};
$('retry').onclick = () => update();
update();
