/* Validate and upgrade a saved editor layout before changing the browser state. */
const LAYOUT_FORMAT = 'time-supermarket-gui-v7';
const LAYOUT_FILE_VERSIONS = /^time-supermarket-gui-v([2-7])$/;
const SHELF_SHAPES = [[1, 1, '1x1'], [1, 2, '1x2'], [2, 1, '1x2'], [2, 2, '2x2']];

function parseLayoutFile(layout, maps, sizes) {
  const version = LAYOUT_FILE_VERSIONS.exec(layout?.format);
  const grid = maps[`${layout?.shop}-${layout?.level}`];
  if (!version || !grid || !Array.isArray(layout.items) || !Array.isArray(layout.blocks))
    throw Error('不是本工具的布局文件');

  const map = graph(grid);
  const used = new Set();
  for (const cell of layout.blocks) {
    if (!Number.isInteger(cell) || map.flat[cell] !== 0 || used.has(cell)) throw Error('非法阻挡物');
    used.add(cell);
  }

  const items = layout.items.map(shelf => {
    if (!shelf || typeof shelf !== 'object') throw Error('非法货架');
    const {i, w, h, k, cat, dir, lv = 1, gem} = shelf;
    const shape = SHELF_SHAPES.some(([width, height, key]) => w === width && h === height && k === key);
    const directionFits = [0, 1, 2, 3].includes(dir) &&
      (w === h || dir % 2 === Number(h > w));
    if (!Number.isInteger(cat) || k !== sizes[cat] || !shape || !directionFits ||
        !Number.isInteger(i) || !Number.isInteger(lv ?? 1) || (lv ?? 1) < 1 || (lv ?? 1) > 60 || gem === true)
      throw Error('非法货架');
    const cells = footprint(map, shelf);
    if (cells.length !== w * h || cells.some(cell => map.flat[cell] !== 0 || used.has(cell)))
      throw Error('货架越界或重叠');
    for (const cell of cells) used.add(cell);
    return {i, w, h, k, cat, dir, lv: Math.ceil((lv ?? 1) / 10) * 10};
  });
  if (!bfs(map, map.s, map.t, used)) throw Error('布局不连通');

  const demands = +version[1] >= 4 && Array.isArray(layout.demands) && layout.demands.length === sizes.length &&
    layout.demands.every(value => value === null || (Number.isInteger(value) && value >= 0 && value <= 10000000))
    ? layout.demands : null;
  return {shop: +layout.shop, level: +layout.level, items, blocks: layout.blocks, gems: layout.gems, demands,
          praiseExp: layout.praiseExp};
}
