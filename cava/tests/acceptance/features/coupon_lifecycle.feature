Feature: Coupons entered by hand and their verification lifecycle

  Background:
    Given a Kabum order subtotal R$ 2,000.00 PIX and a Pichau order subtotal R$ 1,200.00 PIX

  Scenario: Verifying a coupon counts it in the primary total for a week
    Given TATU10 worth R$ 150.00 at Kabum added on 10/12/2026 10:00 by "victor"
    And the clock is 20/12/2026 10:00
    When "ana" verifies TATU10
    Then TATU10 is verified from 20/12/2026 10:00 until 27/12/2026 10:00
    And the coupon list shows TATU10 as verified
    When a plan is made
    Then the primary discount is R$ 150.00 and the optimistic discount is R$ 150.00

  Scenario: A verification older than a week lowers only the optimistic total
    Given TATU10 worth R$ 150.00 at Kabum added on 10/12/2026 10:00 by "victor"
    And "victor" verified TATU10 on 10/12/2026 10:00
    And the clock is 20/12/2026 10:00
    When a plan is made
    Then the primary discount is R$ 0.00 and the optimistic discount is R$ 150.00
    And the coupon list shows TATU10 as unverified, verified on 10/12/2026 10:00 until 17/12/2026 10:00

  Scenario: A coupon that did not work counts in neither total
    Given PICH5 worth R$ 60.00 at Pichau added on 20/12/2026 09:00 by "victor"
    And the clock is 20/12/2026 11:00
    When "victor" marks PICH5 as failed with the note "no checkout"
    Then the coupon list shows PICH5 as failed
    And the history of PICH5 ends with failed by "victor" on 20/12/2026 11:00 with the note "no checkout"
    When a plan is made
    Then the primary discount is R$ 0.00 and the optimistic discount is R$ 0.00

  Scenario: A coupon entered by hand starts unverified
    Given TATU10 worth R$ 150.00 at Kabum added on 20/12/2026 09:00 by "victor"
    And the clock is 20/12/2026 10:00
    Then the coupon list shows TATU10 as unverified
    And the history of TATU10 has 1 event, added by "victor" on 20/12/2026 09:00
    When a plan is made
    Then the primary discount is R$ 0.00 and the optimistic discount is R$ 150.00

  Scenario: A failed coupon that is verified again counts again and keeps its failure in the history
    Given TATU10 worth R$ 150.00 at Kabum added on 20/12/2026 09:00 by "victor"
    And "victor" marked TATU10 as failed on 20/12/2026 09:30
    And the clock is 20/12/2026 10:00
    When "ana" verifies TATU10
    Then the coupon list shows TATU10 as verified
    And the history of TATU10 has the events added, failed, verified
    When a plan is made
    Then the primary discount is R$ 150.00 and the optimistic discount is R$ 150.00

  Scenario: The last instant of the window still counts and the next one does not
    Given TATU10 worth R$ 150.00 at Kabum added on 20/12/2026 09:00 by "victor"
    And "victor" verified TATU10 on 20/12/2026 10:00
    And the clock is 27/12/2026 10:00
    When a plan is made
    Then the primary discount is R$ 150.00 and the optimistic discount is R$ 150.00
    When the clock is 27/12/2026 10:01
    And a plan is made
    Then the primary discount is R$ 0.00 and the optimistic discount is R$ 150.00
