"""Per-customer request ceilings from the ordinary game 1.0.15 rules."""

from math import ceil
from struct import Struct


FLOAT32 = Struct('<f')
MAX_PRAISE_THRESHOLD = 2_147_483_647


def _float32(value):
    return FLOAT32.unpack(FLOAT32.pack(value))[0]


def _configured_averages(entry):
    return [
        max(1, ceil(_float32(_float32(total) / _float32(count)))) if count else 0
        for total, count in zip(entry['values'], entry['buyers'])
    ]


def peak_demands(entry, previous, upgrade_exp, upgrade_ratio):
    """Return the random maximum for each category one point below the upgrade threshold."""
    if upgrade_exp == -1:
        threshold = MAX_PRAISE_THRESHOLD
    else:
        threshold = int(_float32(_float32(upgrade_exp) * _float32(upgrade_ratio)))
    if threshold < 1:
        raise ValueError('口碑升级经验阈值须为正数')
    progress = _float32(_float32(threshold - 1) / _float32(threshold))

    current = _configured_averages(entry)
    if previous is None:
        prior = [(amount + 1) // 2 for amount in current]
    else:
        prior = _configured_averages(previous)

    peaks = []
    for amount, prior_amount in zip(current, prior):
        if amount == 0:
            peaks.append(0)
            continue
        ceiling = max(4, amount)
        start = round(_float32(_float32(prior_amount or ceiling // 2) * _float32(1.2)))
        start = max(4, min(ceiling, start))
        base = round(_float32(_float32(start) + _float32(_float32(ceiling - start) * progress)))
        margin = round(_float32(_float32(base) * _float32(0.1)))
        peaks.append(base + margin)
    return peaks
