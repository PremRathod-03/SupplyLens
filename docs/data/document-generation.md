# Document generation

Generation is sequential and bounded by the selected profile. ReportLab uses fixed metadata and invariant=1. Repeated generation is protected by immutable writes. The tested guarantee is stable logical identity, source digest, and binary SHA-256 for identical canonical inputs. The measured full run generated 1,030 PDFs in 1.50 seconds with a peak resident set of approximately 80 MiB. The measured development run generated 30 PDFs in 0.53 seconds with a peak resident set of approximately 76 MiB.

PDF totals use Decimal values from canonical records. Invoice tax amounts and discrepancies are copied from source lines and are not reconciled or recalculated into purchase-order values.
