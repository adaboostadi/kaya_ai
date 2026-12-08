"""GearShift: procurement specialists that find long-lead equipment you already own.

Specialists (each callable on its own, all share one JSON shape):
  - slip_radar   : which units will arrive late, and which units elsewhere have spare time
  - twin_check   : can this unit safely stand in for that slot (spec + electrical system checks)
  - screen_donors: chains the two for one late unit and lists checked swap options
"""

__version__ = "0.1.0"
