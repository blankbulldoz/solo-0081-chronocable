def compare(left, right):
    changes = []
    for first, second in zip(left, right, strict=True):
        candidate_changed = any(first['candidate'][key] != second['candidate'][key]
                                for key in ('status', 'interval_x2', 'votes', 'peaks_x2'))
        state_changed = first['state'] != second['state']
        output_changed = first['interval_x2'] != second['interval_x2']
        changes.append({'at': first['at'], 'left': first, 'right': second,
                        'candidate_changed': candidate_changed, 'state_changed': state_changed,
                        'output_changed': output_changed})
    return changes
