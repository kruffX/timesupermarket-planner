/* Shared geometry and optimization engine. Coordinates are zero-based row-major. */
const SHAPES=[{w:1,h:1,k:'1x1'},{w:2,h:1,k:'1x2'},{w:1,h:2,k:'1x2'},{w:2,h:2,k:'2x2'}];
function graph(grid){const H=grid.length,W=grid[0].length,N=H*W,flat=grid.flat(),floor=[],adj=Array.from({length:N},()=>[]);let s=-1,t=-1;
 for(let i=0;i<N;i++){if(flat[i]===1)continue;floor.push(i);if(flat[i]===2)s=i;if(flat[i]===3)t=i;const r=Math.floor(i/W),c=i%W;for(const [y,x] of [[r-1,c],[r,c+1],[r+1,c],[r,c-1]])if(y>=0&&y<H&&x>=0&&x<W&&flat[y*W+x]!==1)adj[i].push(y*W+x);}
 return {H,W,N,flat,floor,adj,s,t};}
function bfs(g, s = g.s, t = g.t, blocked = new Set(), unique = false) {
  if (s < 0 || t < 0 || blocked.has(s) || blocked.has(t)) return null;
  const parent = new Int32Array(g.N).fill(-1), distance = new Int32Array(g.N).fill(-1);
  const ways = new Uint8Array(g.N), queue = [s];
  distance[s] = 0;
  ways[s] = 1;
  for (let i = 0; i < queue.length; i++) {
    const u = queue[i];
    if (u === t) {
      if (unique && ways[t] !== 1) return null;
      const path = [];
      for (let v = t; v !== -1; v = parent[v]) path.push(v);
      return path.reverse();
    }
    for (const v of g.adj[u]) {
      if (blocked.has(v)) continue;
      if (distance[v] === -1) {
        parent[v] = u;
        distance[v] = distance[u] + 1;
        ways[v] = ways[u];
        queue.push(v);
      } else if (unique && distance[v] === distance[u] + 1) {
        ways[v] = Math.min(2, ways[v] + ways[u]);
      }
    }
  }
  return null;
}
function footprint(g,a){let r=Math.floor(a.i/g.W),c=a.i%g.W,p=[];if(r<0||c<0||r+a.h>g.H||c+a.w>g.W)return [];for(let y=0;y<a.h;y++)for(let x=0;x<a.w;x++)p.push((r+y)*g.W+c+x);return p;}
function contact(g, a, p, auto = true, faces = 1) {
  const r = Math.floor(a.i / g.W), c = a.i % g.W;
  const sides = [[], [], [], []], corners = [];
  const add = (cells, y, x) => {
    if (y >= 0 && y < g.H && x >= 0 && x < g.W && p.has(y * g.W + x)) cells.push(y * g.W + x);
  };
  for (let x = c; x < c + a.w; x++) {
    add(sides[0], r - 1, x);
    add(sides[2], r + a.h, x);
  }
  for (let y = r; y < r + a.h; y++) {
    add(sides[1], y, c + a.w);
    add(sides[3], y, c - 1);
  }
  for (const y of [r - 1, r + a.h]) for (const x of [c - 1, c + a.w]) add(corners, y, x);
  const allowed = a.w > a.h ? [0, 2] : a.h > a.w ? [1, 3] : [0, 1, 2, 3];
  const hitsFor = dir => {
    if (faces === 8) return sides.flat().concat(corners);
    if (faces === 4) return sides.flat();
    if (faces === 2) return sides[dir].concat(sides[(dir + 2) % 4]);
    return sides[dir];
  };
  const dir = auto ? allowed.reduce((best, d) => hitsFor(d).length > hitsFor(best).length ? d : best)
    : (allowed.includes(a.dir) ? a.dir : allowed[0]);
  const hits = hitsFor(dir);
  return {dir, hits, score: hits.length};
}
function space(g,path){let p=new Set(path),near=new Set();for(let u of path)for(let v of g.adj[u])if(g.flat[v]===0&&!p.has(v))near.add(v);return near;}
function measure(g,path,shelves,faces=1){let p=new Set(path||[]),hits=0,active=0,counts={'1x1':0,'1x2':0,'2x2':0},area=0;for(let a of shelves){let ct=contact(g,a,p,false,faces);hits+=ct.score;active+=ct.score>0;counts[a.k]++;area+=a.w*a.h;}return {space:space(g,path||[]).size,shelves:shelves.length,active,sales:hits,counts,area,length:(path||[]).length};}
function induced(g,path){if(!path||path[0]!==g.s||path.at(-1)!==g.t||new Set(path).size!==path.length)return false;let p=new Set(path);return path.every((u,i)=>g.adj[u].filter(v=>p.has(v)).length===(i===0||i===path.length-1?1:2)&&(!i||g.adj[u].includes(path[i-1])));}
