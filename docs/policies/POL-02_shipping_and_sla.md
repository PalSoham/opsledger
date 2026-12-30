---
doc_id: POL-02
title: Shipping and SLA Policy
effective_date: 2025-02-01
status: active
---

# Shipping and SLA Policy

## 1.1 Standard Transit Times
Standard ground shipping targets **5 business days** from dispatch. Express shipping targets **2 business days** from dispatch. Transit clocks start on the carrier scan date, not the order placement date.

## 1.2 Order Cutoff and Cancellation Window
Orders may be canceled before carrier pickup (`shipment_status = 'preparing'` or `'label_created'`). Once the carrier scans the parcel (`in_transit`), the shipment cannot be canceled outright and must follow the return workflow after delivery.

## 2.1 Lost-in-Transit Claims
A parcel with no carrier tracking scan for **7 consecutive business days** (domestic) or **14 consecutive business days** (international) is considered lost in transit. Customers are eligible for a full refund including outbound shipping fees, or a free replacement shipment.

## 2.2 Late Delivery Shipping Fee Refund
If a shipment arrives more than **5 business days** past its promised SLA date due to carrier delay (excluding weather force majeure), the customer may request a refund of the **outbound shipping fee only**.
*(Note: Overridden for Enterprise tier accounts by `POL-06 §2.2`, which sets the threshold at 2 business days.)*

## 3.1 Partial Failure During Cancellation
If a shipment is successfully canceled with the carrier but the downstream refund call times out or fails, the order is considered in a **partial state**. Operators must not leave this state silent: the system must compensate/flag the record, alert operations, and escalate for manual settlement reconciliation.
