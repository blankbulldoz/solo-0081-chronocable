def gaps(frames):
    spans = []
    pending = None
    seen_lock = False
    for frame in frames:
        if frame['state'] == 'locked':
            seen_lock = True
            if pending:
                spans.append({**pending, 'recovered_at': frame['at'], 'right_censored': False})
                pending = None
        elif seen_lock:
            if pending is None:
                pending = {'began_at': frame['at'], 'last_at': frame['at'],
                           'first_without_interval': None, 'anchor_at': frame['anchor']['at']}
            pending['last_at'] = frame['at']
            if pending['first_without_interval'] is None and frame['interval_x2'] is None:
                pending['first_without_interval'] = frame['at']
    if pending:
        spans.append({**pending, 'recovered_at': None, 'right_censored': True})
    return spans
