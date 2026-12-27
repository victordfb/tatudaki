Feature: Plan quality

  Scenario: Not enough stock makes the line unfulfillable and the plan incomplete (US-BP-9)
    Given line "RTX 5070" qty 3
    And Kabum offers it at R$ 4,000.00 with stock 1, shipping R$ 0.00
    And Pichau offers it at R$ 4,100.00 with stock 1, shipping R$ 0.00
    When I create a buy plan
    Then "RTX 5070" is unfulfillable with "insufficient stock (2 of 3)"
    And the plan is incomplete
    And 0 units of "RTX 5070" come from Kabum
    And 0 units of "RTX 5070" come from Pichau
    And the real total is R$ 0.00

  Scenario: The other lines of an incomplete plan are bought in full at their cheapest
    Given line "RTX 5070" qty 3
    And Kabum offers it at R$ 4,000.00 with stock 2, shipping R$ 0.00
    And line "SSD 1TB" qty 2
    And Kabum offers "SSD 1TB" new at R$ 420.00, shipping R$ 0.00
    And Pichau offers "SSD 1TB" new at R$ 400.00, shipping R$ 10.00
    When I create a buy plan
    Then "RTX 5070" is unfulfillable with "insufficient stock (2 of 3)"
    And the plan is incomplete
    And 2 units of "SSD 1TB" come from Pichau
    And the real total is R$ 810.00

  Scenario: The plan shows its saving against the cheapest single store (US-BP-2)
    Given line "RTX 5070" qty 1 and line "Ryzen 9" qty 1
    And Kabum offers "RTX 5070" new at R$ 10,000.00, shipping R$ 0.00
    And Pichau offers "RTX 5070" new at R$ 8,042.10, shipping R$ 0.00
    And Kabum offers "Ryzen 9" new at R$ 9,980.00, shipping R$ 0.00
    When I create a buy plan
    Then the plan is complete and proven optimal
    And the real total is R$ 18,022.10
    And the cheapest single store is Kabum at R$ 19,980.00, saving R$ 1,957.90 (9.8%)

  Scenario: Without a store selling every item there is no single store to compare with
    Given line "RTX 5070" qty 1 and line "Ryzen 9" qty 1
    And Pichau offers "RTX 5070" new at R$ 8,042.10, shipping R$ 0.00
    And Kabum offers "Ryzen 9" new at R$ 9,980.00, shipping R$ 0.00
    When I create a buy plan
    Then the plan is complete and proven optimal
    And the cheapest single store is n/a

  Scenario: The plan shows its saving against the cheapest offer per item
    Given line "SSD 1TB" qty 1 and line "Cabo SATA" qty 1
    And Kabum offers "SSD 1TB" new at R$ 100.00, shipping R$ 30.00
    And Pichau offers "SSD 1TB" new at R$ 110.00, shipping R$ 0.00
    And Pichau offers "Cabo SATA" new at R$ 50.00, shipping R$ 0.00
    When I create a buy plan
    Then the real total is R$ 160.00
    And the cheapest offer per item totals R$ 180.00, saving R$ 20.00 (11.1%)

  Scenario Outline: One order wins over two at the same real total
    Given line "RTX 5070" qty 1 and line "Ryzen 9" qty 1
    And <store> offers "RTX 5070" new at R$ 600.00, shipping R$ 0.00
    And <store> offers "Ryzen 9" new at R$ 400.00, shipping R$ 0.00
    And <other store> offers "Ryzen 9" new at R$ 400.00, shipping R$ 0.00
    When I create a buy plan
    Then the real total is R$ 1,000.00
    And every item comes from <store> in 1 order

    Examples:
      | store  | other store |
      | Kabum  | Pichau      |
      | Pichau | Kabum       |

  Scenario Outline: The earlier arrival wins at the same real total and number of orders
    Given line "RTX 5070" qty 1
    And <store> offers "RTX 5070" at R$ 3,000.00 with free shipping, arriving 13/01/2027
    And <other store> offers "RTX 5070" at R$ 3,000.00 with free shipping, arriving 18/01/2027
    When I create a buy plan
    Then every item comes from <store> in 1 order

    Examples:
      | store  | other store |
      | Kabum  | Pichau      |
      | Pichau | Kabum       |

  Scenario: The best plan found stands when the solver reaches its time limit
    Given 50 lines with 500 offers
    And the solver reaches its time limit
    When I create a buy plan
    Then the plan buys all 50 lines and is not proven optimal

  Scenario: Every planned item echoes the refs of its line
    Given line "SSD 1TB" qty 3
    And line "SSD 1TB" has refs "TDK-000101, TDK-000104"
    And Kabum offers it at R$ 400.00 with stock 2, shipping R$ 0.00
    And Pichau offers it at R$ 410.00 with stock 5, shipping R$ 0.00
    When I create a buy plan
    Then 2 units of "SSD 1TB" come from Kabum
    And 1 unit of "SSD 1TB" comes from Pichau
    And every planned item of "SSD 1TB" has exactly the refs "TDK-000101, TDK-000104"
