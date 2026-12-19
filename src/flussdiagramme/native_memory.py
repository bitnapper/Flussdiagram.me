"""Budget held native data from available RAM; this is not a process RSS cap."""
import argparse
import math


def parse_budget(value):
    if value == 'auto':
        return value
    try:
        amount = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError('Speicherbudget muss auto oder eine positive MiB-Zahl sein') from exc
    if amount < 1:
        raise argparse.ArgumentTypeError('Speicherbudget muss auto oder eine positive MiB-Zahl sein')
    return amount


def resolve_budget(requested, available_mib):
    if requested != 'auto':
        return requested, {'mode': 'explicit', 'budget_mib': requested}
    if available_mib is None or not math.isfinite(available_mib) or available_mib < 0:
        raise ValueError('Verfügbarer RAM unbekannt; --native-cache-mib ausdrücklich in MiB setzen')
    # Leave room for temporary allocations, model batches, osmium and other processes.
    reserve = max(1024, math.ceil(available_mib / 4))
    budget = math.floor(available_mib) - reserve
    if budget < 1:
        raise ValueError('Zu wenig verfügbarer RAM nach 1024 MiB Mindestreserve; andere Anwendungen schließen')
    return budget, {'mode': 'auto', 'available_mib': available_mib,
                    'reserve_mib': reserve, 'budget_mib': budget}
