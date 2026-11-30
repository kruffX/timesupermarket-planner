"""Gem loadouts and the service limits they apply to ordinary shelves."""

from dataclasses import dataclass


SLOT_TYPES = {'facet': 1001, 'capacity': 1002, 'sell': 1003}
FACETS_BY_ID = {9101: 2, 9102: 4, 9103: 8}


def gem_catalog(item_rows):
    catalog = {slot: [] for slot in SLOT_TYPES}
    slots_by_type = {str(value): slot for slot, value in SLOT_TYPES.items()}
    for row in item_rows:
        slot = slots_by_type.get(row['eSubType'])
        if slot is None:
            continue
        item_id = int(row['nItemTemplateID'])
        value = FACETS_BY_ID[item_id] if slot == 'facet' else int(row['nValue0'])
        catalog[slot].append({'id': item_id, 'name': row['szName'], 'value': value})
    for entries in catalog.values():
        entries.sort(key=lambda entry: entry['id'])
    return catalog


@dataclass(frozen=True)
class ShelfGems:
    facet_id: int = 0
    capacity_id: int = 0
    sell_id: int = 0
    faces: int = 1
    capacity_bonus: int = 0
    sell_bonus: int = 0

    def supply(self, sell, stock, contacts):
        units = contacts * (sell + self.sell_bonus)
        return units if stock is None else min(units, stock + self.capacity_bonus)

    @property
    def path_contact_factor(self):
        return 6 if self.faces == 8 else 2

    def contact_upper_bound(self, walkable):
        # Combine faces * (walkable - path_length) and path_factor * path_length + 2.
        path_factor = self.path_contact_factor
        return self.faces * (path_factor * walkable + 2) // (self.faces + path_factor)


NO_GEMS = ShelfGems()


def resolve_gems(catalog, selection=None):
    if selection is None:
        return NO_GEMS
    if not isinstance(selection, dict) or selection.keys() - SLOT_TYPES.keys():
        raise ValueError('非法宝石配置')
    ids, values = {}, {}
    for slot in SLOT_TYPES:
        item_id = selection.get(slot, 0)
        if type(item_id) is not int:
            raise ValueError('宝石必须使用该槽位的道具 ID')
        ids[slot] = item_id
        if item_id == 0:
            values[slot] = 1 if slot == 'facet' else 0
            continue
        item = next((row for row in catalog.get(slot, ()) if row['id'] == item_id), None)
        if item is None:
            raise ValueError('所选宝石与槽位不匹配')
        values[slot] = item['value']
    return ShelfGems(ids['facet'], ids['capacity'], ids['sell'],
                     values['facet'], values['capacity'], values['sell'])
