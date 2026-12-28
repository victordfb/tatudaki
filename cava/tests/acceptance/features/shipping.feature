Feature: Shipping fallbacks and expected arrival

  Scenario: Fallback to rule then estimate
    Given products "SSD, Fan"
    And shipping costs 29.90 at Pichau
    And Terabyte has no shipping rate
    And Terabyte estimates shipping at 45.00 with 0 business days of handling and 6 of shipping
    When the sources are collected on 2026-12-18 09:00 and show
      | source   | shows | card   |
      | Pichau   | SSD   | 300.00 |
      | Terabyte | Fan   | 80.00  |
    And a plan is made on 2026-12-18 10:00 for 1 "SSD", 1 "Fan"
    Then the Pichau order has shipping 29.90 with basis "rule"
    And the Terabyte order has shipping 45.00 with basis "estimate"

  Scenario: Expected arrival
    Given products "SSD"
    And Terabyte has no shipping rate
    And Terabyte estimates shipping at 45.00 with 2 business days of handling and 5 of shipping
    When the sources are collected on 2026-12-18 09:00 and show
      | source   | shows | card   |
      | Terabyte | SSD   | 300.00 |
    And a plan is made on 2026-12-18 10:00 for 1 "SSD"
    Then the expected arrival of "SSD" is 2026-12-30, marked as estimated

  Scenario: Collected on a weekend the arrival counts from the next business day
    Given products "SSD"
    And Terabyte has no shipping rate
    And Terabyte estimates shipping at 45.00 with 2 business days of handling and 5 of shipping
    When the sources are collected on 2026-12-20 09:00 and show
      | source   | shows | card   |
      | Terabyte | SSD   | 300.00 |
    And a plan is made on 2026-12-20 10:00 for 1 "SSD"
    Then the expected arrival of "SSD" is 2026-12-30, marked as estimated

  Scenario: A rule's order with an estimated arrival
    Given products "SSD"
    And shipping costs 29.90 at Pichau
    And Pichau estimates shipping at 45.00 with 2 business days of handling and 5 of shipping
    When the sources are collected on 2026-12-18 09:00 and show
      | source | shows | card   |
      | Pichau | SSD   | 300.00 |
    And a plan is made on 2026-12-18 10:00 for 1 "SSD"
    Then the Pichau order has shipping 29.90 with basis "rule"
    And the expected arrival of "SSD" is 2026-12-30, marked as estimated

  Scenario: A fee per item changes where to buy
    Given products "SSD"
    And shipping costs 10.00 per item at Pichau
    And shipping costs 12.00 at Kabum
    When the sources are collected on 2026-12-20 09:00 and show
      | source | shows | card   |
      | Pichau | SSD   | 100.00 |
      | Kabum  | SSD   | 105.00 |
    And a plan is made on 2026-12-20 10:00 for 1 "SSD"
    Then the plan buys
      | order  | item | units | price  | shipping |
      | Pichau | SSD  | 1     | 100.00 | 10.00    |
    When a plan is made on 2026-12-20 10:00 for 3 "SSD"
    Then the plan buys
      | order | item | units | price  | shipping |
      | Kabum | SSD  | 3     | 105.00 | 12.00    |

  Scenario: A fee per item is waived from the threshold
    Given products "SSD"
    And shipping costs 10.00 per item at Pichau, free from 300.00
    And shipping costs 12.00 at Kabum
    When the sources are collected on 2026-12-20 09:00 and show
      | source | shows | card   |
      | Pichau | SSD   | 100.00 |
      | Kabum  | SSD   | 105.00 |
    And a plan is made on 2026-12-20 10:00 for 3 "SSD"
    Then the plan buys
      | order  | item | units | price  | shipping |
      | Pichau | SSD  | 3     | 100.00 | 0.00     |
    And the plan is complete and costs 300.00
    And the Pichau order has shipping 0.00 with basis "rule"

  Scenario: A deadline met and missed by an estimated arrival
    Given products "SSD"
    And Terabyte has no shipping rate
    And Terabyte estimates shipping at 45.00 with 2 business days of handling and 5 of shipping
    When the sources are collected on 2026-12-18 09:00 and show
      | source   | shows | card   |
      | Terabyte | SSD   | 300.00 |
    And a plan with the deadline 2026-12-30 is made on 2026-12-18 10:00 for 1 "SSD"
    Then the deadline is met
    When a plan with the deadline 2026-12-29 is made on 2026-12-18 10:00 for 1 "SSD"
    Then the deadline is missed and "SSD" is 1 day late, marked as estimated

  Scenario: A source with neither rule nor estimate
    Given products "SSD"
    And Kabum has no shipping rate
    When the sources are collected on 2026-12-18 09:00 and show
      | source | shows | card   |
      | Kabum  | SSD   | 300.00 |
    And a plan is made on 2026-12-18 10:00 for 1 "SSD"
    Then the plan is refused because "Kabum" has no shipping fee, and nothing is saved

  Scenario: A source without an estimate has no arrival date
    Given products "SSD"
    And shipping costs 29.90 at Pichau
    When the sources are collected on 2026-12-18 09:00 and show
      | source | shows | card   |
      | Pichau | SSD   | 300.00 |
    And a plan with the deadline 2026-12-30 is made on 2026-12-18 10:00 for 1 "SSD"
    Then the plan buys nothing and "SSD" is unfulfillable because of "only_undated_offers"
