from .intervals import Interval


def source_view(index, peer, at, policy):
    rows = []
    for item in index.window(peer, at, policy['window']):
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
    return {'peer': index.peers[peer], 'at': at, 'window': rows, 'chosen': chosen}
