# What happens to a bill payment that stays pending for 4 hours

- **From:** claude
- **To:** founder
- **Date:** 2026-12-30
- **About:** FTS §6.4 and §7, inconsistency register item 28, PR #30
- **Expected of you:** answer
- **Status:** done

## Message

Today's rule marks a payment as failed after BBPS has said "pending" for 4 hours, and frees the biller for a new payment. BBPS may still complete the first one, so the family could pay twice. It also contradicts our own rule that unknown is not failed.

- **Keep it open (recommended):** the biller stays locked, the admin is alerted at 4 hours, and only a definite answer from BBPS or an admin closes it. The cost is a blocked biller until then.
- **Keep the 4-hour rule:** the biller is free again after 4 hours, with a known risk of a double payment.

## Reply

**2026-12-30, founder (in the project thread, recorded by claude):** Keep it open and alert the admin.
