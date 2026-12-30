'use strict';
const $ = id => document.getElementById(id);
const data = JSON.parse($('data').textContent);
const challengeMode = data.mode === 'challenge';
let g,grid,shop=1,level=1,items=[],blocks=new Set(),path=[],candidate=new Set(),selected=null,tool='select',dir=0,history=[],running=false,zoom=40,bounds,hover=-1,seq=0,timer=null;
const cats=['水果','饮料','蔬菜','日用','体育','电子','奢侈','服装','电器'],icons=['🍎','🥤','🥬','🧴','🏀','💻','💎','👕','📺'],sizes=['1x1','1x1','1x1','1x2','1x2','1x2','1x2','1x2','2x2'],palette=['#e9a293','#82b8d8','#a9cb8b','#e2bd88','#dba36d','#97afce','#c5a9db','#dcb4c8','#a6b6b4'];
const canvas=$('canvas'),ctx=canvas.getContext('2d'),TOOL=[['select','↖','选择'],...cats.map((c,i)=>['cat'+i,icons[i],c+' '+sizes[i].replace('x','×')]),['block','▧','阻挡物'],['erase','✕','删除']];let jobId=null,weights=[];const saleTable=data.shelfLevels.map(x=>x.sell),upgradeGold=data.upgradeGold;
let praiseExp = null;
let challengeKey = null;
let presetIdentity = null;
let continuation = null;
const storageSuffix = challengeMode ? '-challenge' : '';
const JOB_KEY = 'timesupermarket-planner-job' + storageSuffix;
const CONTINUATION_KEY = 'timesupermarket-planner-continuation' + storageSuffix;

$('challengeControls').hidden = !challengeMode;
$('experienceHelp').hidden = challengeMode;

function setChallenge(key) {
  const entries = data.challenges[shop];
  challengeKey = Object.hasOwn(entries, key) ? key : Object.keys(entries)[0];
  const selected = entries[challengeKey];
  const guests = new Map(Object.values(entries).map(entry => [entry.guest, entry.name]));
  $('challengeGuest').replaceChildren(...Array.from(guests, ([id, name]) => new Option(name, id)));
  $('challengeGuest').value = selected.guest;
  const stars = Object.entries(entries)
    .filter(([, entry]) => entry.guest === selected.guest)
    .sort(([, a], [, b]) => a.stars - b.stars)
    .map(([key, entry]) => new Option(`${entry.stars} 星`, key));
  $('challengeStars').replaceChildren(...stars);
  $('challengeStars').value = challengeKey;
}

function demandEntry() {
  return challengeMode ? data.challenges[shop][challengeKey] : data.demand[`${shop}-${level}`];
}

function experienceDemands({threshold, start, ceiling}, experience) {
  const f32 = Math.fround;
  const roundEven = value => {
    const lower = Math.floor(value);
    return value - lower === .5 ? lower + lower % 2 : Math.round(value);
  };
  const progress = f32(f32(experience) / f32(threshold));
  return start.map((from, i) => {
    const base = roundEven(f32(f32(from) + f32(f32(ceiling[i] - from) * progress)));
    return base + roundEven(f32(f32(base) * f32(.1)));
  });
}

function setExperience(experience) {
  const profile = demandEntry().experience;
  $('praiseExperience').hidden = !profile;
  if (!profile) {
    praiseExp = null;
    return;
  }
  const maximum = profile.threshold - 1;
  praiseExp = Number.isInteger(experience) && experience >= 0 && experience <= maximum ? experience : maximum;
  for (const id of ['praiseExp', 'praiseExpInput']) {
    $(id).max = maximum;
    $(id).value = praiseExp;
  }
  $('praiseExpLimit').textContent = `/ ${maximum.toLocaleString()} 点${profile.capped ? '（满口碑）' : ''}`;
}

function referenceDemands() {
  const entry = demandEntry();
  return entry.experience ? experienceDemands(entry.experience, praiseExp) : entry.peak;
}

function setWeights(values, source) {
  const reference = referenceDemands();
  const label = challengeMode ? '首领需求' : '单客上界';
  weights = (values ?? reference).slice();
  $('demandSource').textContent = source;
  $('weights').innerHTML = weights.map((value, i) =>
    `<label class="weightrow"><span>${icons[i]} ${cats[i]}<br><small>${label} ${reference[i]}</small></span><input type="number" min="0" max="10000000" value="${value ?? ''}" placeholder="待填" data-cat="${i}" aria-label="${cats[i]}单客目标"></label>`
  ).join('');
  for (const input of $('weights').querySelectorAll('input')) {
    input.oninput = () => {
      weights[Number(input.dataset.cat)] = input.validity.valid && input.value !== '' ? input.valueAsNumber : null;
      $('demandSource').textContent = '已手动调整品类目标。';
      clearStatus('需求已修改，需重新求解。');
      message();
      updateStats();
    };
  }
}

function setExperienceDemands(experience, values, source) {
  setExperience(experience);
  const defaultSource = challengeMode ? `玩家 ${demandEntry().unlockLevel} 级解锁。` : (praiseExp === null
    ? '使用已导入的单客峰值。重新导入 Settings 即可按经验调整。'
    : '按所选经验的单客随机上界。');
  setWeights(values, source ?? defaultSource);
}

const gemControls = {facet: 'gemFacet', capacity: 'gemCapacity', sell: 'gemSell'};
const gemCatalog = data.gems ?? {};
const stockTable = data.shelfLevels.map(level => level.capacity);
let gemSelection, gemEffects;

function setGems(selection = {}) {
  if (!selection || typeof selection !== 'object' || Array.isArray(selection) ||
      Object.keys(selection).some(slot => !Object.hasOwn(gemControls, slot))) throw Error('非法宝石配置');
  const ids = {}, effects = {};
  for (const slot of Object.keys(gemControls)) {
    const id = selection[slot] ?? 0;
    const gem = gemCatalog[slot]?.find(option => option.id === id);
    if (id !== 0 && !gem) throw Error('宝石与槽位不匹配');
    ids[slot] = id;
    effects[slot] = gem?.value ?? (slot === 'facet' ? 1 : 0);
  }
  gemSelection = ids;
  gemEffects = effects;
  for (const [slot, control] of Object.entries(gemControls)) $(control).value = ids[slot];
}

for (const [slot, control] of Object.entries(gemControls)) {
  const select = $(control);
  for (const gem of gemCatalog[slot] ?? [])
    select.add(new Option(slot === 'facet' ? gem.name : `${gem.name} +${gem.value}`, gem.id));
  select.onchange = () => {
    remember();
    setGems({...gemSelection, [slot]: Number(select.value)});
    refresh();
    clearStatus('宝石配置已修改，需重新求解。');
  };
}
setGems();

const levelsByShop = new Map();
let mapCount = 0;
for (const key of Object.keys(data.maps)) {
  const [shopId, praise] = key.split('-').map(Number);
  if (challengeMode && !data.challenges[shopId]) continue;
  if (!levelsByShop.has(shopId)) levelsByShop.set(shopId, []);
  levelsByShop.get(shopId).push(praise);
  mapCount++;
}
$('mapCount').textContent = mapCount;
for (const shopId of [...levelsByShop.keys()].sort((a, b) => a - b)) {
  $('shop').add(new Option(`${shopId} 店`, shopId));
  levelsByShop.get(shopId).sort((a, b) => a - b);
}
for(let [id,icon,label] of TOOL){let b=document.createElement('button');b.className='tool';b.dataset.tool=id;b.innerHTML=`<span class="ico">${icon}</span>${label}`;b.onclick=()=>setTool(id);$('tools').append(b);}
function setTool(t){tool=t;selected=null;for(let b of $('tools').children)b.classList.toggle('sel',b.dataset.tool===t);draw();updateStats();}
function message(s=''){$('message').textContent=s;}
function snapshot(){return {items:items.map(a=>({...a})),blocks:[...blocks],gems:{...gemSelection},preset:presetIdentity};}
function remember(){history.push(snapshot());if(history.length>50)history.shift();$('undo').disabled=false;}
function restore(s){setGems(s.gems);items=s.items.map(a=>({...a}));blocks=new Set(s.blocks);presetIdentity=s.preset ?? null;selected=null;refresh();}
function setContinuation(session) {
  continuation = session;
  $('solve').textContent = session ? '继续求解' : '开始求解';
  if (session) sessionStorage.setItem(CONTINUATION_KEY, JSON.stringify(session));
  else sessionStorage.removeItem(CONTINUATION_KEY);
}

function clearStatus(text = '手动布局 · 尚未进行最优性证明。') {
  setContinuation(null);
  $('status').textContent = text;
  $('status').className = 'status';
  $('progress').style.width = '0';
  $('log').textContent = '';
}
function loadMap(s, l, challenge = s === shop ? challengeKey : null) {
  if (running) stop();
  const levels = levelsByShop.get(s);
  if (!levels.includes(l)) l = levels[0];
  shop = s;
  level = l;
  $('shop').value = s;
  $('level').replaceChildren(...levels.map(praise => new Option(`${praise} 口碑`, praise)));
  $('level').value = l;
  grid = data.maps[`${s}-${l}`];
  g = graph(grid);
  items = [];
  blocks = new Set();
  presetIdentity = null;
  history = [];
  selected = null;
  hover = -1;
  const rows = g.floor.map(i => Math.floor(i / g.W));
  const cols = g.floor.map(i => i % g.W);
  bounds = {
    r0: Math.max(0, Math.min(...rows) - 1), r1: Math.min(g.H - 1, Math.max(...rows) + 1),
    c0: Math.max(0, Math.min(...cols) - 1), c1: Math.min(g.W - 1, Math.max(...cols) + 1),
  };
  $('mapInfo').textContent = `原图 ${g.H} × ${g.W} · 可摆地面 ${g.floor.length - 2} 格`;
  $('boardTitle').textContent = `${s} 店 · ${l} 口碑`;
  $('undo').disabled = true;
  clearStatus('尚未运行自动求解。');
  if (challengeMode) setChallenge(challenge);
  setExperienceDemands();
  refresh();
  fit();
  message();
}
function occupied(){let m=new Map();for(let a of items)for(let i of footprint(g,a))m.set(i,a);return m;}
function blockedCells(shelves, obstacles) {
  const used = new Set(obstacles);
  for (const shelf of shelves) for (const cell of footprint(g, shelf)) used.add(cell);
  return used;
}
function refresh(){path=bfs(g,g.s,g.t,blockedCells(items,blocks))||[];candidate=space(g,path);draw();updateStats();}
function fit(){let w=bounds.c1-bounds.c0+1,h=bounds.r1-bounds.r0+1;zoom=Math.max(16,Math.min(68,Math.floor(Math.min(($('viewport').clientWidth-38)/w,($('viewport').clientHeight-38)/h))));draw();}
function rounded(x,y,w,h,r,fill,stroke){ctx.beginPath();ctx.roundRect(x,y,w,h,r);if(fill){ctx.fillStyle=fill;ctx.fill();}if(stroke){ctx.strokeStyle=stroke;ctx.stroke();}}
function line(x1,y1,x2,y2,col,width=1){ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.strokeStyle=col;ctx.lineWidth=width;ctx.stroke();ctx.lineWidth=1;}
function text(t,x,y,size,color='#27423d',weight='500'){ctx.font=`${weight} ${size}px sans-serif`;ctx.fillStyle=color;ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(t,x,y);}
function xy(i){return [(i%g.W-bounds.c0)*zoom,(Math.floor(i/g.W)-bounds.r0)*zoom];}
function door(x,y,entry,colors){let z=zoom,c=entry?'#267c5c':'#b56243';rounded(x+z*.12,y+z*.09,z*.76,z*.82,z*.09,colors.door,c);rounded(x+z*.25,y+z*.2,z*.5,z*.6,z*.04,c);ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(x+z*.63,y+z*.53,z*.035,0,7);ctx.fill();text(entry?'↪':'✓',x+z*.47,y+z*.48,z*.37,'#fff','bold');}
function crate(x,y){let z=zoom;rounded(x+z*.17,y+z*.17,z*.66,z*.66,z*.07,'#bfa080','#866749');line(x+z*.22,y+z*.22,x+z*.78,y+z*.78,'#876849',z*.07);line(x+z*.78,y+z*.22,x+z*.22,y+z*.78,'#876849',z*.07);}
function drawShelf(shelf, pathCells, colors) {
  const [x, y] = xy(shelf.i);
  const width = shelf.w * zoom, height = shelf.h * zoom;
  const midpointX = x + width / 2, midpointY = y + height / 2;
  const category = shelf.cat ?? 0;
  const active = contact(g, shelf, pathCells, false, gemEffects.facet).score > 0;
  const isSelected = selected === shelf;
  const facesDown = shelf.dir === 2;
  const levelSize = Math.max(8, zoom * .23);

  rounded(x + 2, y + 2, width - 4, height - 4, Math.min(6, zoom * .13),
          colors.shelf, isSelected ? colors.selection : colors.shelfEdge);
  rounded(x + zoom * .12, y + zoom * .13, width - zoom * .24, height - zoom * .26,
          zoom * .08, palette[category], '#58706a');
  text(icons[category], midpointX, midpointY + zoom * (facesDown ? .07 : -.07), zoom * .55, '#263b40');
  const labelY = facesDown ? y + Math.max(5, zoom * .19) : y + height - Math.max(5, zoom * .16);
  text('Lv' + (shelf.lv || 1), midpointX, labelY, levelSize, '#263b40', 'bold');

  const [arrowX, arrowY] = [[midpointX, y + 2], [x + width - 2, midpointY],
                            [midpointX, y + height - 2], [x + 2, midpointY]][shelf.dir];
  const [dx, dy] = [[0, -1], [1, 0], [0, 1], [-1, 0]][shelf.dir];
  const back = zoom * .18, side = zoom * .12;
  ctx.fillStyle = '#24473e';
  ctx.beginPath();
  ctx.moveTo(arrowX, arrowY);
  ctx.lineTo(arrowX - dx * back - dy * side, arrowY - dy * back + dx * side);
  ctx.lineTo(arrowX - dx * back + dy * side, arrowY - dy * back - dx * side);
  ctx.fill();

  if (!active) {
    ctx.fillStyle = '#fff9';
    ctx.fillRect(x + 2, y + 2, width - 4, height - 4);
    text('!', midpointX, midpointY, zoom * .4, '#9e4b28', 'bold');
  }
  if (isSelected) {
    ctx.strokeStyle = colors.selection;
    ctx.lineWidth = 3;
    ctx.strokeRect(x + 2, y + 2, width - 4, height - 4);
    ctx.lineWidth = 1;
  }
}
const mapColors = {
  light: {
    wall: '#d8dfda', wallLine: '#c3cec6', floorA: '#faf9f2', floorB: '#f2f1e7',
    grid: '#d5dcd2', path: '#f9e6a4', arrow: '#926525', space: '#b5dfe3',
    door: '#fffaf1', shelf: '#f9fcf9', shelfEdge: '#6c7870', selection: '#197a65',
  },
  dark: {
    wall: '#182321', wallLine: '#425850', floorA: '#31473e', floorB: '#2b4038',
    grid: '#4a6257', path: '#594528', arrow: '#f4cf83', space: '#386369',
    door: '#b8c8bf', shelf: '#c2d0c6', shelfEdge: '#809a8c', selection: '#8ee4c5',
  },
};

function draw() {
  if (!g) return;
  const colors = mapColors[document.documentElement.dataset.theme] || mapColors.light;
  const {r0, r1, c0, c1} = bounds;
  const z = zoom, width = (c1 - c0 + 1) * z, height = (r1 - r0 + 1) * z;
  const scale = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  canvas.style.width = width + 'px';
  canvas.style.height = height + 'px';
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  const pathCells = new Set(path), showSpace = $('showSpace').checked;
  for (let row = r0; row <= r1; row++) {
    for (let col = c0; col <= c1; col++) {
      const i = row * g.W + col, [x, y] = xy(i), wall = g.flat[i] === 1;
      ctx.fillStyle = wall ? colors.wall : pathCells.has(i) ? colors.path
        : showSpace && candidate.has(i) ? colors.space : (row + col) % 2 ? colors.floorA : colors.floorB;
      ctx.fillRect(x, y, z, z);
      ctx.strokeStyle = wall ? colors.wallLine : colors.grid;
      ctx.strokeRect(x + .5, y + .5, z - 1, z - 1);
      if (wall) line(x + z * .25, y + z * .68, x + z * .68, y + z * .25, colors.wallLine);
      if (blocks.has(i)) crate(x, y);
    }
  }
  if (path.length) {
    ctx.beginPath();
    for (const [index, cell] of path.entries()) {
      const [x, y] = xy(cell);
      if (index) ctx.lineTo(x + z / 2, y + z / 2);
      else ctx.moveTo(x + z / 2, y + z / 2);
    }
    ctx.strokeStyle = colors.arrow;
    ctx.lineWidth = Math.max(2, z * .085);
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.stroke();
    ctx.lineWidth = 1;
    ctx.fillStyle = colors.arrow;
    for (let index = 1; index < path.length - 1; index++) {
      const [x, y] = xy(path[index]), [nextX, nextY] = xy(path[index + 1]);
      const dx = Math.sign(nextX - x), dy = Math.sign(nextY - y);
      ctx.beginPath();
      ctx.moveTo(x + z / 2 + dx * z * .16, y + z / 2 + dy * z * .16);
      ctx.lineTo(x + z / 2 - dx * z * .04 - dy * z * .09, y + z / 2 - dy * z * .04 + dx * z * .09);
      ctx.lineTo(x + z / 2 - dx * z * .04 + dy * z * .09, y + z / 2 - dy * z * .04 - dx * z * .09);
      ctx.fill();
    }
  }
  for (const shelf of items) drawShelf(shelf, pathCells, colors);
  door(...xy(g.s), true, colors);
  door(...xy(g.t), false, colors);
  if (hover >= 0 && g.flat[hover] === 0 && !running) {
    const shelf = shapeFor(hover);
    for (const cell of shelf ? footprint(g, shelf) : [hover]) {
      const [x, y] = xy(cell);
      ctx.strokeStyle = colors.selection;
      ctx.lineWidth = 2;
      ctx.strokeRect(x + 2, y + 2, z - 4, z - 4);
    }
    ctx.lineWidth = 1;
  }
}
window.addEventListener('planner-theme-change', draw);

function layoutUpgradeGold(shelves) {
  return shelves.reduce((total, shelf) => total + upgradeGold[(shelf.lv || 1) - 1], 0);
}

function levelCountLabels(counts) {
  return counts.flatMap((count, level) => count ? [`Lv${level} × ${count}`] : []);
}

function updateStats() {
  const totals = measure(g, path, items, gemEffects.facet), pathCells = new Set(path);
  const counts = Array(9).fill(0), contacts = Array(9).fill(0);
  const supply = Array(9).fill(0), stock = Array(9).fill(0), byLevel = Array(61).fill(0);
  const categoryLevels = cats.map(() => Array(byLevel.length).fill(0));
  let levelSum = 0;
  for (const shelf of items) {
    const category = shelf.cat ?? 0, level = shelf.lv || 1;
    const hits = contact(g, shelf, pathCells, false, gemEffects.facet).score;
    const full = stockTable[level - 1] + gemEffects.capacity;
    counts[category]++;
    contacts[category] += hits;
    stock[category] += full;
    supply[category] += Math.min(hits * (saleTable[level - 1] + gemEffects.sell), full);
    byLevel[level]++;
    categoryLevels[category][level]++;
    levelSum += level;
  }
  const distribution = levelCountLabels(byLevel);
  $('mShelves').textContent = `${totals.active}/${totals.shelves}`;
  $('mSales').textContent = totals.sales;
  $('mLength').textContent = totals.length;
  $('mGold').textContent = items.length ? layoutUpgradeGold(items).toLocaleString() : '—';
  $('extra').textContent = items.length
    ? `${distribution.join(' · ')}｜平均等级 ${(levelSum / items.length).toFixed(2)}｜阻挡物 ${blocks.size} 个`
    : `阻挡物 ${blocks.size} 个`;
  $('counts').innerHTML = cats.map((category, i) => {
    const goal = weights[i], missing = goal === null ? '—' : Math.max(0, goal - supply[i]);
    const levels = levelCountLabels(categoryLevels[i]);
    const breakdown = levels.length ? `<div class="shelf-level-counts">${levels.map(label => `<span>${label}</span>`).join('')}</div>` : '';
    return `<tr><td>${icons[i]} ${category}${breakdown}</td><td>${counts[i]}</td><td>${goal ?? '?'}</td><td>${supply[i]}</td><td class="${missing > 0 ? 'shortfall' : ''}">${missing}</td><td>${contacts[i]}</td><td>${stock[i]}</td></tr>`;
  }).join('');
  $('selection').textContent = selected
    ? `${cats[selected.cat]} ${selected.k.replace('x', '×')} · Lv${selected.lv || 1} · 朝向 ${['上','右','下','左'][selected.dir]} · 接触 ${contact(g, selected, pathCells, false, gemEffects.facet).score} 面`
    : '未选中货架';
  if (selected) $('manualLevel').value = selected.lv || 1;
  $('boardHint').textContent = path.length ? '当前路线为实际摆放阻挡物后的最短路' : '当前入口与出口不连通';
}
function shapeFor(i){if(!tool.startsWith('cat'))return null;let cat=+tool.slice(3),k=sizes[cat],w=k==='1x1'?1:k==='1x2'?(dir%2?1:2):2,h=k==='1x1'?1:k==='1x2'?(dir%2?2:1):2;return {i,w,h,k,cat,dir,lv:Math.max(10,Math.min(60,Math.ceil((+$('manualLevel').value||10)/10)*10))};}
function valid(a,ignore=null){let f=footprint(g,a),o=occupied();return f.length===a.w*a.h&&f.every(i=>g.flat[i]===0&&(!o.has(i)||o.get(i)===ignore));}
function edit(i,erase=false){if(running||i<0||g.flat[i]!==0)return;let o=occupied(),a=o.get(i);if(erase||tool==='erase'){if(!a&&!blocks.has(i))return;remember();if(a)items=items.filter(x=>x!==a);blocks.delete(i);selected=null;}else if(tool==='select'){selected=a||null;draw();updateStats();return;}else if(tool==='block'){if(a){message('请先删除货架');return;}remember();if(blocks.has(i))blocks.delete(i);else blocks.add(i);}else{let b=shapeFor(i);if(!b||!valid(b)){message('货架越界或与现有货架重叠');return;}remember();for(let v of footprint(g,b))blocks.delete(v);items.push(b);selected=b;}
 let old=history.at(-1);refresh();if(!path.length){restore(old);history.pop();$('undo').disabled=!history.length;message('该操作会堵死入口到出口的通道，已撤销。');return;}clearStatus();message();}
function rotate(){if(running)return;if(selected){let a={...selected,dir:(selected.dir+1)%4};if(a.k==='1x2'){[a.w,a.h]=[a.h,a.w];}if(!valid(a,selected)){message('旋转后越界或发生重叠');return;}remember();let old=history.at(-1);for(let i of footprint(g,a))blocks.delete(i);items[items.indexOf(selected)]=a;selected=a;refresh();if(!path.length){restore(old);history.pop();$('undo').disabled=!history.length;message('旋转会堵死通道，已撤销');return;}clearStatus();}else{dir=(dir+1)%4;message('新货架方向：'+['上','右','下','左'][dir]);draw();}}
function locate(e){let r=canvas.getBoundingClientRect(),c=Math.floor((e.clientX-r.left)/zoom)+bounds.c0,y=Math.floor((e.clientY-r.top)/zoom)+bounds.r0;if(c<bounds.c0||c>bounds.c1||y<bounds.r0||y>bounds.r1)return -1;return y*g.W+c;}
canvas.onclick=e=>edit(locate(e));canvas.oncontextmenu=e=>{e.preventDefault();edit(locate(e),true);};canvas.onmousemove=e=>{let i=locate(e);if(i!==hover){hover=i;$('coord').textContent=i<0?'坐标 —':`行 ${Math.floor(i/g.W)+1} · 列 ${i%g.W+1}`;draw();}};canvas.onmouseleave=()=>{hover=-1;draw();};
function configuration() {
  return {
    shop, level, praiseExp, challenge: challengeKey, demands: weights.slice(), gems: {...gemSelection}, confirmed: true,
    maxLevel: Math.max(10, Math.min(60, Math.floor((+$('maxLevel').value || 60) / 10) * 10)),
    seconds: Math.max(1, Math.min(86400, Number($('seconds').value) || 60)),
    workers: Math.max(1, Math.min(32, Math.floor(+$('workers').value || 4))),
  };
}
function searchKey(config) {
  const {shop, level, praiseExp, challenge, demands, gems, maxLevel} = config;
  return JSON.stringify([shop, level, praiseExp, challenge, demands, gems.facet, gems.capacity, gems.sell, maxLevel]);
}
function lock(on){running=on;for(let el of document.querySelectorAll('#controls input,#controls select,#controls button'))el.disabled=on;for(let id of ['gameImport','png','gameExport'])$(id).disabled=on;$('stop').disabled=!on;$('solve').disabled=on;$('undo').disabled=on||!history.length;}
function applyResult(res) {
  const proposedPath = bfs(g, g.s, g.t, blockedCells(res.shelves, res.blocks));
  if (!proposedPath || proposedPath.length !== res.path.length ||
      proposedPath.some((cell, index) => cell !== res.path[index])) throw Error('结果路径验证失败');
  if (measure(g, proposedPath, res.shelves, gemEffects.facet).sales !== res.score)
    throw Error('前后端接触面数校验失败');
  if (layoutUpgradeGold(res.shelves) !== res.upgradeGold) throw Error('前后端升级金币校验失败');
  items = res.shelves.map(shelf => ({...shelf}));
  blocks = new Set(res.blocks);
  selected = null;
  refresh();
}
async function api(url, request) {
  const settings = request === undefined ? {} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(request),
  };
  const response = await fetch(url, settings);
  const data = await response.json();
  if (!response.ok) {
    const error = Error(data.error || 'HTTP ' + response.status);
    error.status = response.status;
    error.payload = data;
    throw error;
  }
  return data;
}

function monitorJob(session) {
  const {id, config, startedAt} = session;
  const requestSeq = ++seq;
  jobId = id;
  $('stop').disabled = false;
  let lastGold = null;

  async function poll() {
    if (requestSeq !== seq) return;
    let job;
    try {
      job = await api('/api/job/' + id);
    } catch (error) {
      if (requestSeq !== seq) return;
      if (error.status === 404) {
        setContinuation(null);
        finish('求解任务已结束或服务已重启，可以重新求解。');
      }
      else {
        $('status').textContent = '正在重新连接求解任务…';
        timer = setTimeout(poll, 1000);
      }
      return;
    }
    if (requestSeq !== seq) return;
    const result = job.result;
    let failure = job.error;
    if (result) {
      try {
        applyResult(result);
      } catch (error) {
        failure = error.message;
      }
      const gold = result.upgradeGold.toLocaleString();
      if (lastGold !== result.upgradeGold) {
        $('log').textContent = `${result.elapsed.toFixed(1)} 秒 · 升级金币 ${gold}\n` +
          $('log').textContent.slice(0, 1800);
        lastGold = result.upgradeGold;
      }
      let status = 'CP-SAT 搜索中';
      if (job.done) {
        if (result.optimal) status = '已证明升级金币最低（当前模型）';
        else if (job.status === 'STOPPED') status = '已停止 · 保留目前最省金币的可行解';
        else status = '目前最省金币的可行解 · 尚未证明最优';
      }
      $('status').textContent = `${status}\n升级金币 ${gold} · ${result.elapsed.toFixed(1)} 秒`;
      $('status').className = 'status ' + (result.optimal && !failure ? 'good' : '');
    } else if (job.done) {
      $('status').textContent = job.status === 'INFEASIBLE' ? '当前需求与等级上限下无可行布局。'
        : job.status === 'STOPPED' ? '已停止，尚无可行解。' : '时限内没有找到满足需求的解，原布局保留。';
    }
    if (job.done) {
      setContinuation(job.canResume && !failure ? session : null);
      finish(failure ? '求解失败：' + failure : undefined);
      return;
    }
    timer = setTimeout(poll, 350);
    $('progress').style.width = Math.min(99, (Date.now() - startedAt) / 10 / config.seconds) + '%';
  }

  poll();
}

async function solve() {
  if (running) return;
  const config = configuration();
  if (config.demands.some(value => value === null) || !config.demands.some(value => value > 0)) {
    message('各品类请填 0–10000000 的整数，至少一个品类大于 0。');
    return;
  }
  const initialLayout = snapshot();
  const startedAt = Date.now();
  const resumeId = continuation && searchKey(config) === searchKey(continuation.config) ? continuation.id : null;
  remember();
  message();
  $('log').textContent = '';
  $('progress').style.width = '0';
  lock(true);
  $('stop').disabled = true;
  try {
    const {id} = await api('/api/solve', {...config, resumeId});
    const session = {id, config, startedAt, initialLayout};
    sessionStorage.setItem(JOB_KEY, JSON.stringify(session));
    $('status').textContent = resumeId ? '正在继续搜索更省金币的布局…' : 'CP-SAT 正在建立升级金币优化模型…';
    monitorJob(session);
  } catch (error) {
    if (error.status === 410) setContinuation(null);
    finish('求解失败：' + error.message);
  }
}

function resumeJob() {
  const saved = sessionStorage.getItem(JOB_KEY) || sessionStorage.getItem(CONTINUATION_KEY);
  if (!saved) return false;
  try {
    const session = JSON.parse(saved);
    const {config, initialLayout, id} = session;
    if (!/^[a-f0-9]{32}$/.test(id) || !data.maps[`${config.shop}-${config.level}`])
      throw Error('无效的求解记录');
    if (challengeMode && !Object.hasOwn(data.challenges[config.shop] ?? {}, config.challenge))
      throw Error('无效的挑战求解记录');
    loadMap(config.shop, config.level, config.challenge);
    setExperienceDemands(config.praiseExp ?? session.praiseExp, config.demands, '已恢复之前的求解目标。');
    config.praiseExp = praiseExp;
    $('maxLevel').value = config.maxLevel;
    $('seconds').value = config.seconds;
    $('workers').value = config.workers;
    restore(initialLayout);
    remember();
    lock(true);
    $('status').textContent = '正在恢复求解任务…';
    sessionStorage.setItem(JOB_KEY, JSON.stringify(session));
    monitorJob(session);
    return true;
  } catch {
    sessionStorage.removeItem(JOB_KEY);
    setContinuation(null);
    return false;
  }
}

function finish(message) {
  clearTimeout(timer);
  seq++;
  jobId = null;
  sessionStorage.removeItem(JOB_KEY);
  lock(false);
  $('progress').style.width = '100%';
  if (message) $('status').textContent = message;
}
async function stop() {
  if (!running || !jobId) return;
  const id = jobId, requestSeq = seq;
  $('stop').disabled = true;
  try {
    await api('/api/stop', {id});
    if (requestSeq === seq && id === jobId) $('status').textContent = '正在停止 CP-SAT，保留当前最好解…';
  } catch (error) {
    if (requestSeq !== seq || id !== jobId) return;
    message(error.message);
    $('stop').disabled = false;
  }
}
function download(content,name,type){let url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function filePrefix(){return `shop_${shop}_level_${level}`;}
$('gameImport').onclick = () => $('file').click();
let importRequest = 0;
$('file').onchange = async () => {
  const file = $('file').files[0];
  if (!file) return;
  const request = ++importRequest;
  try {
    const contents = JSON.parse(await file.text());
    const legacy = typeof contents?.format === 'string';
    const layout = legacy ? parseLayoutFile(contents, data.maps, sizes) : await api('/api/import', contents);
    if (running || request !== importRequest) return;
    if (!levelsByShop.has(layout.shop)) throw Error('该店铺缺少挑战顾客配置。');
    setGems(layout.gems);
    loadMap(layout.shop, layout.level, layout.challenge);
    if (challengeMode && legacy) layout.demands = null;
    setExperienceDemands(layout.praiseExp, layout.demands, layout.demands ? '从布局恢复的设计需求。' : undefined);
    restore({...layout, preset: legacy ? null : {slot: layout.slot, name: layout.name}});
    clearStatus(legacy ? '已导入旧版工作台布局。' : '已导入游戏预设，评价和统计按当前布置计算。');
  } catch (error) {
    if (request === importRequest) {
      const detail = error.message.startsWith('只能导入本系统') ? error.message
        : '只能导入本系统导出的游戏预设或旧版工作台布局。' + error.message;
      message('导入失败：' + detail);
    }
  } finally {
    if (request === importRequest) $('file').value = '';
  }
};
$('png').onclick=()=>{hover=-1;draw();let a=document.createElement('a');a.href=canvas.toDataURL('image/png');a.download=filePrefix()+'.png';a.click();};
$('maxLevel').onchange = () => clearStatus('等级上限已修改，需要重新求解。');
function changeExperience(experience) {
  setExperienceDemands(experience);
  updateStats();
  clearStatus('口碑经验已修改，需重新求解。');
  message();
}
function changeChallenge(key) {
  setChallenge(key);
  setExperienceDemands();
  updateStats();
  clearStatus('挑战目标已修改，需重新求解。');
  message();
}
$('challengeGuest').onchange = event => {
  const key = Object.keys(data.challenges[shop]).find(key => key.startsWith(event.target.value + '-'));
  changeChallenge(key);
};
$('challengeStars').onchange = event => changeChallenge(event.target.value);
$('praiseExp').oninput = event => changeExperience(event.target.valueAsNumber);
$('praiseExpInput').onchange = event => {
  const input = event.target;
  if (!input.validity.valid || !Number.isInteger(input.valueAsNumber)) {
    input.value = praiseExp;
    message(`口碑经验请填 0–${input.max} 的整数。`);
    return;
  }
  changeExperience(input.valueAsNumber);
};
const exportDialog = $('exportDialog');
const exportToGame = exportDialog.dataset.directExport === 'true';
const exportSlot = $('slot');
const exportControls = ['doExport', 'cancelExport', 'presetName', 'slot'].map($);
let overwriteToken = null;

function setExportPrompt(text, token = null) {
  overwriteToken = token;
  $('exportInfo').textContent = text;
  $('doExport').textContent = token ? '覆盖并写入' : '生成 JSON';
  $('cancelExport').textContent = token ? '换个槽位' : '取消';
}

$('exportHint').textContent = exportToGame
  ? '生成 JSON 会写入游戏 Normal 存档下的对应店铺。'
  : '下载后，将文件复制到游戏存档对应店铺的 layout 目录，再打开游戏里的「布局预设」。';

$('gameExport').onclick = () => {
  const suffix = challengeMode ? `${demandEntry().name}${demandEntry().stars}星挑战` : '升级金币优化';
  $('presetName').value = presetIdentity?.name || `${shop}店${level}口碑-${suffix}`;
  exportSlot.value = presetIdentity?.slot ?? exportSlot.defaultValue;
  const {x, y} = data.coords[`${shop}-${level}`];
  setExportPrompt(`自动坐标偏移 (${x}, ${y}) · ${items.length} 件货架 / ${blocks.size} 个路障。`);
  $('exportRouteWarning').hidden = !path.length || Boolean(bfs(g, g.s, g.t, blockedCells(items, blocks), true));
  exportDialog.showModal();
};
$('cancelExport').onclick = () => {
  if (overwriteToken) {
    setExportPrompt('请选择另一个槽位。');
    exportSlot.focus();
  } else {
    exportDialog.close();
  }
};
exportSlot.oninput = () => {
  if (overwriteToken) setExportPrompt('');
};
exportDialog.oncancel = event => {
  if ($('doExport').disabled) event.preventDefault();
};

async function exportPreset() {
  if (!exportSlot.validity.valid || !Number.isInteger(exportSlot.valueAsNumber)) {
    setExportPrompt('槽位索引须为 0–4 的整数。');
    return;
  }
  for (const control of exportControls) control.disabled = true;
  try {
    const config = {
      slot: exportSlot.valueAsNumber,
      name: $('presetName').value,
      gems: {...gemSelection},
      planner: {...(challengeMode ? {challenge: challengeKey} : {praiseExp}), demands: weights.slice()},
    };
    const endpoint = exportToGame ? '/api/export-to-game' : '/api/export';
    const request = {shop, level, items, blocks: [...blocks], config};
    if (exportToGame && overwriteToken) request.overwriteToken = overwriteToken;
    const result = await api(endpoint, request);
    const preset = exportToGame ? result.preset : result;
    presetIdentity = {slot: preset.nSlotIndex, name: preset.szName};
    if (exportToGame) {
      message(`已写入游戏目录中的 ${result.file}。`);
    } else {
      download(JSON.stringify(preset, null, 2), `layout_${preset.nSlotIndex}.json`, 'application/json');
    }
    exportDialog.close();
  } catch (error) {
    const token = exportToGame && error.status === 409 ? error.payload?.overwriteToken : null;
    setExportPrompt(token ? error.message : '导出失败：' + error.message, token);
  } finally {
    for (const control of exportControls) control.disabled = false;
    if (overwriteToken && exportDialog.open) $('cancelExport').focus();
  }
}
$('doExport').onclick = exportPreset;
$('shop').onchange=() =>loadMap(+$('shop').value,+$('level').value);$('level').onchange=() =>loadMap(+$('shop').value,+$('level').value);$('reset').onclick=()=>{remember();items=[];blocks.clear();selected=null;refresh();clearStatus();};$('undo').onclick=()=>{if(history.length){restore(history.pop());$('undo').disabled=!history.length;clearStatus();}};$('fit').onclick=fit;$('plus').onclick=()=>{zoom=Math.min(100,zoom+5);draw();};$('minus').onclick=()=>{zoom=Math.max(12,zoom-5);draw();};$('showSpace').onchange=draw;$('rotate').onclick=rotate;$('manualLevel').onchange=()=>{if(selected&&!running){remember();selected.lv=Math.max(10,Math.min(60,Math.ceil((+$('manualLevel').value||10)/10)*10));refresh();clearStatus();}};$('solve').onclick=solve;$('stop').onclick=stop;window.addEventListener('keydown',e=>{if(['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName)||running)return;if(e.key.toLowerCase()==='r')rotate();});if (!resumeJob()) loadMap(Number($('shop').value), 1);setTool('select');api('/api/health').then(d=>{if(!d.ortools)message('OR-Tools 尚未安装，手动编辑与导出仍可用。请安装 requirements.txt。');}).catch(e=>message(e.message));
