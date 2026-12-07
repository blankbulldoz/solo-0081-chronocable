from .intervals import Interval


def source_view(peer, at, items, policy):
    """Age the collected window and pick the representing eligible exchange.

    ``items`` is the recorded window slice: already ordered by tick and then
    exchange ID, including failed exchanges.  This function owns both policy
    facts that belong to the source view: whether an exchange has crossed the
    freshness limit (age equal to the limit is stale) and which eligible
    exchange represents the source (lowest delay, then most recent tick, then
    lexicographically smallest ID).
    """
    rows = []
    for item in items:
        age = at - item['exchange']['at']
        measurement = item['measurement']
        status = measurement['status']
        interval = None
        if status == 'usable':
            status = 'eligible' if age < policy['fresh'] else 'stale'
            interval = Interval(*measurement['interval_x2']).expanded(2 * policy['drift'] * age).pair()
        rows.append({
            'id': item['exchange']['id'], 'at': item['exchange']['at'], 'age': age,
            'status': status, 'delay_x2': measurement['delay_x2'], 'interval_x2': interval,
        })
    candidates = (row for row in rows if row['status'] == 'eligible')
    chosen = min(candidates, key=lambda row: (row['delay_x2'], -row['at'], row['id']), default=None)
    return {'peer': peer, 'at': at, 'window': rows, 'chosen': chosen}
