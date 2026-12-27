Feature: Condition and stale offers

  Scenario: A used offer is not bought when used is not allowed (US-BP-3)
    Given line "SSD 1TB" qty 1
    And OLX offers "SSD 1TB" used at R$ 180.00, shipping R$ 30.00
    And Kabum offers "SSD 1TB" new at R$ 399.90, shipping R$ 0.00
    When I create a buy plan
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90

  Scenario: A used offer is bought when used is allowed
    Given line "SSD 1TB" qty 1
    And line "SSD 1TB" allows used offers
    And OLX offers "SSD 1TB" used at R$ 180.00, shipping R$ 30.00
    And Kabum offers "SSD 1TB" new at R$ 399.90, shipping R$ 0.00
    When I create a buy plan
    Then the plan buys "SSD 1TB" from OLX at R$ 180.00 for a real total of R$ 210.00

  Scenario: Allowing used offers does not prefer them
    Given line "SSD 1TB" qty 1
    And line "SSD 1TB" allows used offers
    And OLX offers "SSD 1TB" used at R$ 380.00, shipping R$ 30.00
    And Kabum offers "SSD 1TB" new at R$ 399.90, shipping R$ 0.00
    When I create a buy plan
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90

  Scenario Outline: Refurbished and unknown offers are not bought on a new-only line
    Given line "SSD 1TB" qty 1
    And OLX offers "SSD 1TB" <condition> at R$ 180.00, shipping R$ 30.00
    And Kabum offers "SSD 1TB" new at R$ 399.90, shipping R$ 0.00
    When I create a buy plan
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90

    Examples:
      | condition   |
      | refurbished |
      | unknown     |

  Scenario Outline: Refurbished and unknown offers are bought when used is allowed
    Given line "SSD 1TB" qty 1
    And line "SSD 1TB" allows used offers
    And OLX offers "SSD 1TB" <condition> at R$ 180.00, shipping R$ 30.00
    And Kabum offers "SSD 1TB" new at R$ 399.90, shipping R$ 0.00
    When I create a buy plan
    Then the plan buys "SSD 1TB" from OLX at R$ 180.00 for a real total of R$ 210.00

    Examples:
      | condition   |
      | refurbished |
      | unknown     |

  Scenario: Stale offers are excluded unless included (US-BP-9)
    Given now is 20/12/2026 10:00
    And line "SSD 1TB" qty 1
    And Pichau offers "SSD 1TB" at R$ 300.00 with free shipping, seen 19/12/2026 09:00
    And Kabum offers "SSD 1TB" at R$ 399.90 with free shipping, seen 20/12/2026 09:30
    When I create a buy plan
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90
    And the plan does not use stale data and is as of 20/12/2026 09:30
    When I include stale offers
    Then the plan buys "SSD 1TB" from Pichau at R$ 300.00 for a real total of R$ 300.00
    And the plan uses stale data and is as of 19/12/2026 09:00

  Scenario: Recent offers of a Failing source are stale
    Given now is 20/12/2026 10:00
    And line "SSD 1TB" qty 1
    And Pichau is a Failing source
    And Pichau offers "SSD 1TB" at R$ 300.00 with free shipping, seen 20/12/2026 09:00
    And Kabum offers "SSD 1TB" at R$ 399.90 with free shipping, seen 20/12/2026 09:30
    When I create a buy plan
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90
    And the plan does not use stale data and is as of 20/12/2026 09:30
    When I include stale offers
    Then the plan buys "SSD 1TB" from Pichau at R$ 300.00 for a real total of R$ 300.00
    And the plan uses stale data and is as of 20/12/2026 09:00

  Scenario: Including stale offers does not flag a plan that buys a cheaper fresh one
    Given now is 20/12/2026 10:00
    And line "SSD 1TB" qty 1
    And Pichau offers "SSD 1TB" at R$ 450.00 with free shipping, seen 19/12/2026 09:00
    And Kabum offers "SSD 1TB" at R$ 399.90 with free shipping, seen 20/12/2026 09:30
    When I include stale offers
    Then the plan buys "SSD 1TB" from Kabum at R$ 399.90 for a real total of R$ 399.90
    And the plan does not use stale data and is as of 20/12/2026 09:30
