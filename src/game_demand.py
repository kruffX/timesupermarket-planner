"""Per-customer demand in ordinary rounds and special guest challenges."""

from math import ceil
from struct import Struct


FLOAT32 = Struct('<f')
MAX_PRAISE_THRESHOLD = 2_147_483_647


def _float32(value):
    return FLOAT32.unpack(FLOAT32.pack(value))[0]


def special_guest_demand(count, coefficient):
    """The boss buys the full configured amount. Escorts buy half that amount."""
    return int(_float32(_float32(count) * _float32(coefficient)))


def _configured_averages(entry):
    return [
        max(1, ceil(_float32(_float32(total) / _float32(count)))) if count else 0
        for total, count in zip(entry['values'], entry['buyers'])
    ]


def demand_profile(entry, previous, upgrade_exp, upgrade_ratio):
    """Keep the inputs needed to calculate each category's demand at any experience."""
    capped = upgrade_exp == -1
    if capped:
        threshold = MAX_PRAISE_THRESHOLD
    else:
        threshold = int(_float32(_float32(upgrade_exp) * _float32(upgrade_ratio)))
    if threshold < 1:
        raise ValueError('口碑升级经验阈值须为正数')
    current = _configured_averages(entry)
    if previous is None:
        prior = [(amount + 1) // 2 for amount in current]
    else:
        prior = _configured_averages(previous)

    ceilings = [max(4, amount) if amount else 0 for amount in current]
    starts = []
    for ceiling, prior_amount in zip(ceilings, prior):
        start = round(_float32(_float32(prior_amount or ceiling // 2) * _float32(1.2)))
        starts.append(min(ceiling, max(4, start)))
    return {'threshold': threshold, 'capped': capped, 'start': starts, 'ceiling': ceilings}


def demands_at_experience(profile, experience):
    """Apply the game's float32 interpolation and Unity rounding to per-customer demand."""
    threshold = profile['threshold']
    if type(experience) is not int or not 0 <= experience < threshold:
        raise ValueError('口碑经验须在当前等级范围内')
    progress = _float32(_float32(experience) / _float32(threshold))
    peaks = []
    for start, ceiling in zip(profile['start'], profile['ceiling']):
        base = round(_float32(_float32(start) + _float32(_float32(ceiling - start) * progress)))
        margin = round(_float32(_float32(base) * _float32(0.1)))
        peaks.append(base + margin)
    return peaks


def peak_demands(entry, previous, upgrade_exp, upgrade_ratio):
    """Return the random maximum for each category one point below the upgrade threshold."""
    profile = demand_profile(entry, previous, upgrade_exp, upgrade_ratio)
    return demands_at_experience(profile, profile['threshold'] - 1)
