# Run in this order

| Set | Expected |
| --- | --- |
| 1_clean | APPROVED, total Rs 5,900 |
| 2_qty_gst_mismatch | FLAGGED: 2 units not delivered (Rs 1,180 with GST); GST billed 990, should be 900 on 10 units (Rs 90 over). Payable for 8 units: Rs 4,720; billed Rs 5,990 |
| 3_duplicate (after set 1) | DUPLICATE: INV-101 already seen |
