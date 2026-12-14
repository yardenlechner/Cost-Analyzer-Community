# Checking a result

Start with the [synthetic baseline](REBUILD.md#check-the-baseline). Sum the partitions at the same hour. Adding each partition’s maximum across different hours can overstate machine demand.

For a local comparison, [validate the capture](VALIDATION.md) and align the machine, partition roster, usage period, clock, activity rules, caps and reductions. Record missing hours separately from measured zero. Compare underlying values before display rounding and inspect the contributors at the reference hour even if the model peaks elsewhere.

A synthetic check establishes behavior for its inputs. A matching total alone cannot validate a monthly peak, pricing rules or a vendor report. See [supported reference formats](USAGE.md#scrt-comparisons).
