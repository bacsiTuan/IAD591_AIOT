"""Independent reference tariff. Does not import product billing/config code."""
from decimal import Decimal

def reference_fee(seconds,monthly=False):
    if seconds<0:raise ValueError('Ground-truth duration cannot be negative')
    minutes=int(seconds//60)
    if monthly or minutes<=5:return Decimal('0.00')
    # Independent interval lookup: each hour-band has $0.50 for positions 1..29
    # and $1 for positions 30..60. Exact half-hours are in the higher tier.
    band=(minutes-1)//60
    position=minutes-band*60
    return (Decimal(band)+Decimal('.50' if position<30 else '1.00')).quantize(Decimal('.01'))

TARIFF_FIXTURES=[(0,'0.00'),(299,'0.00'),(300,'0.00'),(359,'0.00'),(360,'0.50'),
 (1740,'0.50'),(1799,'0.50'),(1800,'1.00'),(1801,'1.00'),(3540,'1.00'),
 (3599,'1.00'),(3600,'1.00'),(3601,'1.00'),(3660,'1.50'),(5399,'1.50'),
 (5400,'2.00'),(7199,'2.00'),(7200,'2.00'),(7260,'2.50')]
