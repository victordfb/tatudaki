Feature: Deadline

  Scenario: An on-time offer beats a cheaper late one (US-BP-8)
    Given the deadline is 15/01/2027
    And line "RTX 5070" qty 1
    And Kabum offers "RTX 5070" at R$ 3,000.00 with free shipping, arriving 13/01/2027
    And Pichau offers "RTX 5070" at R$ 2,700.00 with free shipping, arriving 18/01/2027
    When I create a buy plan
    Then the plan buys "RTX 5070" from Kabum at R$ 3,000.00 for a real total of R$ 3,000.00
    And the deadline is met with no late items

  Scenario: The least late plan is chosen when the deadline cannot be met (US-BP-8)
    Given the deadline is 15/01/2027
    And line "RTX 5070" qty 1 and line "SSD 1TB" qty 1
    And Pichau offers "RTX 5070" at R$ 2,700.00 with free shipping, arriving 18/01/2027
    And Terabyte offers "RTX 5070" at R$ 2,600.00 with free shipping, arriving 20/01/2027
    And Kabum offers "SSD 1TB" at R$ 400.00 with free shipping, arriving 14/01/2027
    And Pichau offers "SSD 1TB" at R$ 350.00 with free shipping, arriving 17/01/2027
    When I create a buy plan
    Then 1 unit of "RTX 5070" comes from Pichau
    And 1 unit of "SSD 1TB" comes from Kabum
    And the real total is R$ 3,100.00
    And the deadline is missed with late items "RTX 5070: 3 days"

  Scenario: Arriving on the deadline day is on time and one day later is not
    Given the deadline is 15/01/2027
    And line "RTX 5070" qty 1
    And Kabum offers "RTX 5070" at R$ 3,000.00 with free shipping, arriving 15/01/2027
    And Pichau offers "RTX 5070" at R$ 2,700.00 with free shipping, arriving 16/01/2027
    When I create a buy plan
    Then the plan buys "RTX 5070" from Kabum at R$ 3,000.00 for a real total of R$ 3,000.00
    And the deadline is met with no late items

  Scenario: Only the units that cannot arrive on time are late
    Given the deadline is 15/01/2027
    And line "SSD 1TB" qty 2
    And Kabum offers "SSD 1TB" at R$ 400.00 with free shipping, stock 1, arriving 14/01/2027
    And Pichau offers "SSD 1TB" at R$ 350.00 with free shipping, arriving 17/01/2027
    When I create a buy plan
    Then 1 unit of "SSD 1TB" comes from Kabum
    And 1 unit of "SSD 1TB" comes from Pichau
    And the real total is R$ 750.00
    And the deadline is missed with late items "SSD 1TB: 2 days"

  Scenario: Between equally late offers the cheaper one is bought
    Given the deadline is 15/01/2027
    And line "RTX 5070" qty 1
    And Pichau offers "RTX 5070" at R$ 2,700.00 with free shipping, arriving 18/01/2027
    And Terabyte offers "RTX 5070" at R$ 2,650.00 with free shipping, arriving 18/01/2027
    When I create a buy plan
    Then the plan buys "RTX 5070" from Terabyte at R$ 2,650.00 for a real total of R$ 2,650.00
    And the deadline is missed with late items "RTX 5070: 3 days"
