import sys

sys.path.insert(0, '../instrument/')
from Valon.instr_Valon5015 import Valon5015

lo1 = Valon5015('valon_lo1', "10.0.100.32")

lo1.reference('EXT')
lo1.frequency(6.0e9)
lo1.power(0)
lo1.output(True)

print(lo1.frequency(force_read=True), lo1.power(force_read=True))
print(lo1.status)

lo1.output(False)
lo1.close()
