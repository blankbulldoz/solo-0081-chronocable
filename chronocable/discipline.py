from .intervals import Interval


class Discipline:
    def __init__(self, policy):
        self.policy = policy
        self.state = 'seeking'
        self.streak = 0
        self.anchor = None

    def advance(self, at, decision):
        actual = None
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
            if self._can_hold(at):
                self.state = 'holding'
                age = at - self.anchor['at']
                actual = Interval(*self.anchor['interval_x2']).expanded(2 * self.policy['drift'] * age).pair()
            else:
                self.state = 'unsynchronized' if self.anchor else 'seeking'
        return {'state': self.state, 'streak': self.streak, 'interval_x2': actual, 'anchor': self.anchor,
                'anchor_age': at - self.anchor['at'] if self.anchor else None}

    def _can_hold(self, at):
        return self.anchor is not None and at - self.anchor['at'] < self.policy['hold']
