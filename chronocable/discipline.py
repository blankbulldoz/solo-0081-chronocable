from .intervals import Interval


class Discipline:
    def __init__(self, policy):
        self.policy = policy
        self.state = 'seeking'
        self.streak = 0
        self.anchor = None

    def advance(self, at, decision):
        actual = None
        continuation = None
        if decision['status'] == 'consensus':
            self.streak = min(self.streak + 1, self.policy['acquire'])
            retained = self.state == 'locked' or self._can_hold(at)
            if retained or self.streak >= self.policy['acquire']:
                self.state = 'locked'
                actual = decision['interval_x2']
                self.anchor = {'at': at, 'interval_x2': actual, 'contributors': decision['contributors']}
            else:
                self.state = 'acquiring'
        else:
            self.streak = 0
            continuation = self._continuation(at, decision)
            if continuation is not None:
                # 延续帧沿用旧锚点和它的过期刻度，分歧本身不刷新锚点或获取计数。
                self.state = 'holding'
                actual = continuation['actual_x2']
            elif self._can_hold(at):
                self.state = 'holding'
                age = at - self.anchor['at']
                actual = Interval(*self.anchor['interval_x2']).expanded(2 * self.policy['drift'] * age).pair()
            else:
                self.state = 'unsynchronized' if self.anchor else 'seeking'
        return {'state': self.state, 'streak': self.streak, 'interval_x2': actual, 'anchor': self.anchor,
                'anchor_age': at - self.anchor['at'] if self.anchor else None,
                'continuation': continuation}

    def _can_hold(self, at):
        return self.anchor is not None and at - self.anchor['at'] < self.policy['hold']

    def _continuation(self, at, decision):
        """分歧帧的锚点延续：旧锚点未过期，且扩张后恰好只与一个达标峰相交。"""
        if not self.policy['extend'] or decision['status'] != 'ambiguous' or not self._can_hold(at):
            return None
        age = at - self.anchor['at']
        held = Interval(*self.anchor['interval_x2']).expanded(2 * self.policy['drift'] * age)
        hits = [Interval(*peak) for peak in decision['peaks_x2'] if held.intersects(Interval(*peak))]
        if len(hits) != 1:
            return None
        shared = held.intersection(hits[0])
        return {
            'held_anchor_x2': held.pair(),
            'peak_x2': hits[0].pair(),
            'actual_x2': shared.pair(),
            'contributors': [w for w in decision['witnesses']
                             if Interval(*w['interval_x2']).intersects(hits[0])],
        }
