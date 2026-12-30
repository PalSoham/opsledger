---
doc_id: POL-09
title: Chargebacks and Disputes Policy
effective_date: 2025-03-01
status: active
---

# Chargebacks and Disputes Policy

## 1.1 Active Chargeback Freeze
When an order has an open payment dispute or chargeback (`has_chargeback = 1`), support agents **must not issue a refund** through OpsLedger. Issuing a refund during an active chargeback risks double recovery by the customer (bank reversal plus manual refund).

## 1.2 Required Escalation Action
Orders with active chargebacks must be escalated directly to the **Billing & Disputes** team with the order ID, shipment tracking proof, and any prior refund history attached.

## 2.1 Closed Disputes
Only after a chargeback is formally marked closed/withdrawn in the payment ledger may standard eligibility checks under `POL-01` resume.
