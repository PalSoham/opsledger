---
doc_id: POL-07
title: Cancellations and Restocking Policy
effective_date: 2025-01-15
status: active (partially superseded by ADD-2026-09)
---

# Cancellations and Restocking Policy

## 1.1 Pre-Dispatch Cancellations
Orders canceled while in `preparing` or `label_created` status receive a **100% refund** including outbound shipping fees with **0% restocking fee**.

## 1.2 In-Transit Orders
If an order has already entered `in_transit` status, cancellation cannot be guaranteed. A return request must be created once delivered, or the shipment intercepted by carrier ops if eligible under Enterprise escalation.

## 2.1 Restocking Fee Schedule (Original Baseline)
Change-of-mind returns requested **15 days or more** after delivery incur a **15% restocking fee** on the item subtotal. Returns within **14 days** incur **0%**.
*(Note: Conflict/override — Enterprise tier pays 0% under `POL-06 §2.1`; defective items pay 0% under `POL-08 §1.2`; Pro tier pays 5% effective 2026-09-01 under `ADD-2026-09 §1.1`.)*

## 2.2 Non-Returnable Custom Bundles
Custom-configured enterprise bundles opened after delivery may only be returned if defective (`POL-08`).
