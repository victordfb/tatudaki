Feature: Purchase tracking: record what was bought, compare it with the plan, re-plan the rest and dismiss

  Background:
    Given the clock is 28/12/2026 09:00
    And the saved list "Upgrade" has plan v1 made on 20/12/2026 10:00 and plan v2 made on 21/12/2026 10:00 with the orders:
      | order | source   | line | item  | units | unit price | shipping |
      | 1     | Kabum    | 1    | Ryzen | 1     | 4,166.70   | 30.00    |
      | 2     | Pichau   | 2    | RAM   | 2     | 440.00     | 20.00    |
      | 3     | Terabyte | 3    | SSD   | 1     | 290.00     | 10.00    |
    And the list "Upgrade" is marked "para comprar" by "victor"

  Scenario: Recording an order stores its deviation and freezes the plan
    When "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 with tracking "BR123"
    Then the deviation of order 1 of "Upgrade" is R$ 33.30 and 0.79%
    And the list "Upgrade" is frozen
    And the purchase status of "Upgrade" shows order 1 recorded as paid R$ 4,230.00 with tracking "BR123"
    And the purchase status of "Upgrade" shows order 2 as not recorded
    And the purchase status of "Upgrade" shows order 3 as not recorded
    And the plan total is within the 2% target for "Upgrade"
    And a monitoring run still collects the products of "Upgrade" but no longer re-plans the whole list
    And re-planning the whole list "Upgrade" is refused as ShoppingListNotReplannable

  Scenario: Re-planning the remaining keeps the recorded order and plans only the other lines
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 with tracking "BR123"
    When "victor" asks to re-plan the remaining of "Upgrade"
    Then plan v3 of "Upgrade" keeps order 1 exactly as in plan v2
    And plan v3 of "Upgrade" buys only the lines 2 and 3 in its new orders
    And plan v2 of "Upgrade" is unchanged
    And the list "Upgrade" is frozen and still to buy
    And the purchase status of "Upgrade" shows order 1 recorded as paid R$ 4,230.00 with tracking "BR123"
    And the purchase status of "Upgrade" shows order 2 as not recorded
    And the purchase status of "Upgrade" shows order 3 as not recorded

  Scenario: Another recorded order and a new request keep both recorded orders fixed
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 with tracking "BR123"
    And "victor" asks to re-plan the remaining of "Upgrade"
    And "victor" records order 2 of plan v3 of "Upgrade" paid R$ 905.00
    When "victor" asks to re-plan the remaining of "Upgrade"
    Then plan v4 of "Upgrade" keeps orders 1 and 2 exactly as in plan v3
    And plan v4 of "Upgrade" buys only the line 3 in its new orders
    And the purchase status of "Upgrade" shows order 1 recorded as paid R$ 4,230.00 with tracking "BR123"
    And the purchase status of "Upgrade" shows order 3 as not recorded

  Scenario: A coupon used in a recorded purchase becomes verified for a week
    Given TATU10 worth R$ 150.00 at Kabum added on 10/12/2026 10:00 by "victor"
    When "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 placed on 20/12/2026 10:00 using TATU10
    Then TATU10 is verified from 20/12/2026 10:00 until 27/12/2026 10:00
    And the history of TATU10 ends with verified by "victor" on 20/12/2026 10:00 for the purchase
    And the record reports TATU10 as verified

  Scenario: A coupon the plan applied is verified when the person does not say which were used
    Given TATU10 worth R$ 150.00 at Kabum added on 10/12/2026 10:00 by "victor"
    And plan v3 of "Upgrade" applies TATU10 to order 1
    When "victor" records order 1 of plan v3 of "Upgrade" paid R$ 4,080.00 placed on 20/12/2026 10:00
    Then TATU10 is verified from 20/12/2026 10:00 until 27/12/2026 10:00

  Scenario: An unknown or older coupon never fails the record
    Given TATU10 worth R$ 150.00 at Kabum added on 10/12/2026 10:00 by "victor"
    And "ana" verified TATU10 on 26/12/2026 10:00
    When "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 placed on 20/12/2026 10:00 using TATU10, NOPE
    Then the record reports TATU10 as already_verified_later
    And the record reports NOPE as unknown_coupon
    And the list "Upgrade" is frozen

  Scenario: Dismissing a list with a reason takes it out of everything
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00
    When "victor" dismisses the list "Upgrade" with the reason "comprado fora"
    Then the list "Upgrade" is not shown among the lists to buy
    And the dismissed lists show "Upgrade" with the reason "comprado fora" and its deviation of R$ 33.30
    And a monitoring run neither collects the products of "Upgrade" nor re-plans it
    And re-planning the remaining of "Upgrade" is refused as NotToBuy
    And recording order 2 of plan v2 of "Upgrade" paid R$ 900.00 is refused as ListDismissed
    And marking the list "Upgrade" again is refused as ListDismissed

  Scenario: Only the latest plan version can be recorded
    When "victor" tries to record order 1 of plan v1 of "Upgrade" paid R$ 100.00
    Then the record is refused as PlanSuperseded
    And the list "Upgrade" is not frozen

  Scenario: A quote list cannot be marked to buy
    Given the quote list "Quote" has one plan made on 22/12/2026 10:00 with the orders:
      | order | source | line | item | units | unit price | shipping |
      | 1     | Kabum  | 1    | Fan  | 1     | 100.00     | 10.00    |
    When "victor" tries to mark the list "Quote"
    Then the marking is refused as QuoteListCannotBeBought

  Scenario: Recording the same order again is a replay
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 with tracking "BR123"
    When "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 with tracking "BR123"
    Then the record is a replay of the stored purchase
    And "Upgrade" has 1 purchase

  Scenario: Recording an order again with other data is refused
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00
    When "victor" tries to record order 1 of plan v2 of "Upgrade" paid R$ 4,000.00
    Then the record is refused as OrderAlreadyRecorded
    And "Upgrade" has 1 purchase

  Scenario Outline: A listing with a per-customer limit bought recently warns, and only within 30 days
    Given a Kabum listing limited to 1 unit per customer
    And the saved list "Primeira" has one plan made on 15/11/2026 10:00 with the orders:
      | order | source | line | item | units | unit price | shipping | offer   |
      | 1     | Kabum  | 1    | GPU  | 1     | 500.00     | 10.00    | limited |
    And the saved list "Segunda" has one plan made on 22/12/2026 10:00 with the orders:
      | order | source | line | item | units | unit price | shipping | offer   |
      | 1     | Kabum  | 1    | GPU  | 1     | 500.00     | 10.00    | limited |
    And the list "Primeira" is marked "para comprar" by "victor"
    And the list "Segunda" is marked "para comprar" by "victor"
    And "victor" records order 1 of plan v1 of "Primeira" paid R$ 510.00 placed on <placed>
    Then the purchase status of "Segunda" <outcome> for order 1

    Examples:
      | placed           | outcome                                                 |
      | 28/11/2026 09:00 | warns that the limit of 1 was already used on 28/11/2026 |
      | 28/11/2026 10:00 | warns that the limit of 1 was already used on 28/11/2026 |
      | 28/12/2026 08:00 | warns that the limit of 1 was already used on 28/12/2026 |
      | 28/11/2026 08:59 | does not warn                                           |

  Scenario: An order that arrived and what was paid for shipping correct the shipping estimate
    Given the Kabum shipping estimate is R$ 45.00 with 2 handling days and 5 shipping days
    And three Kabum orders were recorded, paid R$ 1,000.00 each, with shipping paid R$ 20.00, R$ 30.00 and R$ 40.00
    And their arrivals were recorded after 3, 4 and 5 business days
    Then the adjusted Kabum estimate is a fee of R$ 30.00 and 2 shipping days
    And a plan made afterwards charges Kabum R$ 30.00 for shipping and still marks it as an estimate

  Scenario: Two recorded shipping fees are not enough to change the estimate
    Given the Kabum shipping estimate is R$ 45.00 with 2 handling days and 5 shipping days
    And 2 Kabum orders were recorded, paid R$ 1,000.00 each, with shipping paid R$ 20.00, R$ 30.00
    Then the adjusted Kabum estimate is a fee of R$ 45.00 and 5 shipping days

  Scenario: An arrival is recorded in business days and shown on the order
    Given "victor" records order 1 of plan v2 of "Upgrade" paid R$ 4,230.00 placed on 18/12/2026 09:00
    When "ana" records that order 1 of "Upgrade" arrived on 23/12/2026
    Then the purchase status of "Upgrade" shows order 1 arrived on 23/12/2026 after 3 business days
    And recording the arrival of order 1 of "Upgrade" again is refused as ArrivalAlreadyRecorded
