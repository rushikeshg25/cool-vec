const colors = {Ice:'#68dbff', Rock:'#ff8061', Gas:'#ffc760', Life:'#63edaa'};
const map = document.querySelector('#map');
const sky = map.parentNode;
for (const label of document.querySelectorAll('.key span')) {
  label.style.setProperty('--color', colors[label.textContent]);
}

export function planet(world, id) {
  const body = document.createElement('span');
  body.className = 'planet';
  body.style.setProperty('--color', colors[world.group]);
  body.style.rotate = (id % 2 ? 1 : -1) * (12 + id * 13 % 28) + 'deg';
  if (id % 5 === 0 || world.group === 'Gas') body.classList.add('rings');
  return body;
}

const stars = document.createElement('canvas');
sky.prepend(stars);
function backdrop() {
  const w = stars.width = sky.clientWidth;
  const h = stars.height = sky.clientHeight;
  const ctx = stars.getContext('2d');
  for (let i=0; i<w*h/1150; i++) {
    const x = Math.random()*w, y = Math.random()*h;
    ctx.fillStyle = 'rgba(218,209,255,' + Math.random()*.8 + ')';
    ctx.fillRect(x, y, 1.6, 1.6);
    if (i % 30 === 0) {
      ctx.fillRect(x-3,y,8,1);
      ctx.fillRect(x,y-3,1,8);
    }
  }
}
new ResizeObserver(backdrop).observe(sky);

export function draw(worlds, scores, hits, select) {
  const order = worlds.map((_, i) => i).sort((a,b) => scores[b]-scores[a]);
  map.replaceChildren();
  const sun = document.createElement('span');
  sun.className = 'sun';
  sun.textContent = '✦';
  map.append(sun);
  let start = 0;
  for (let ring=0; start<worlds.length; ring++) {
    const size = Math.min(5 + ring*3, worlds.length-start);
    const orbit = document.createElement('div');
    orbit.className = 'orbit';
    const radius = (ring+1) * 88 / Math.ceil((Math.sqrt(49+24*worlds.length)-7)/6);
    orbit.style.width = orbit.style.height = radius + '%';
    map.append(orbit);
    order.slice(start, start+size).forEach((id,i) => {
      const angle = (i/size + ring*.08 - .28)*2*Math.PI;
      const x = Math.cos(angle)*radius/2, y = Math.sin(angle)*radius/2;
      const point = document.createElement('button');
      const world = worlds[id];
      const rank = hits.findIndex(hit => hit.id === id);
      point.className = 'point';
      point.style.left = 50+x+'%';
      point.style.top = 50+y+'%';
      point.style.setProperty('--size', (rank >= 0 ? 47 : 25+id*7%15)+'px');
      point.title = world.name + ' · ' + world.text;
      const label = document.createElement('span');
      label.textContent = (rank >= 0 ? rank+1+' · ' : '') + world.name;
      if (rank >= 0) {
        point.classList.add('match');
        const ray = document.createElement('div');
        ray.className = 'ray';
        ray.style.setProperty('--x', x);
        ray.style.setProperty('--y', y);
        map.append(ray);
      }
      point.append(planet(world,id), label);
      point.onclick = () => select(id);
      map.append(point);
    });
    start += size;
  }
}

let zoom = 1, left = 0, top = 0;
function move(change) {
  zoom = Math.min(4,Math.max(.7,zoom*change));
  map.style.transform = 'translate('+left+'px,'+top+'px) scale('+zoom+')';
}
document.getElementById('in').onclick = () => move(1.25);
document.getElementById('out').onclick = () => move(.8);
document.getElementById('fit').onclick = () => {
  left = top = 0;
  zoom = 1;
  move(1);
};
sky.onpointerdown = event => {
  if (!event.target.closest('button')) sky.setPointerCapture(event.pointerId);
};
sky.onpointermove = event => {
  if (sky.hasPointerCapture(event.pointerId)) {
    left += event.movementX;
    top += event.movementY;
    move(1);
  }
};
