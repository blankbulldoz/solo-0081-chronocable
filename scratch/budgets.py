# Budget arithmetic verification for anchor born at tick 8
r0 = 8.0   # anchor half-width, microseconds
drift = 1.0  # us per tick
for name, B in (('tight', 14.0), ('wide', 25.0)):
    amax = int(B - r0)            # largest integer age with r0 + drift*age <= B
    print(name, 'budget', B, 'amax_age=', amax, 'last tick=', 8 + amax,
          'first failing tick=', 8 + amax + 1,
          'checks:', r0 + drift*amax, '<=', B, '|', r0 + drift*(amax+1), '>', B)
print('hold deadline: last age = hold-1 = 9 -> last tick 17; first no-hold tick 18')
# hold=8 variant aligning both
hold = 8
print('variant hold=8: hold last age =', hold-1, 'last tick', 8+hold-1)
# drift=3 anchor width
for d in (2, 3):
    # anchor half width at tick 8 under drift d: recompute from source windows
    pass
