"""MAS observer station (phase 7): the prototype's monitor loop, rebuilt for the town event protocol.

observe (signed event push from every town) → derive state → metrics → detect → predict →
attribute → recommend. Passive: nothing it computes is sent to a town.
"""

__version__ = "0.7.0"
