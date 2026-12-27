Feature: Extras that unlock a discount

  Scenario: The extra pays off (US-BP-7)
    Given line "Cooler" qty 1 at Kabum R$ 270.00, shipping R$ 30.00, free from R$ 290.00
    And useful extra "Pasta térmica" at Kabum R$ 25.00
    When I create a buy plan
    Then "Pasta térmica" x1 appears under Extras without refs and the real total is R$ 295.00
    And the Kabum order has shipping R$ 0.00

  Scenario: The extra does not pay off
    Given line "Cooler" qty 1 at Kabum R$ 270.00, shipping R$ 30.00, free from R$ 290.00
    And useful extra "Pasta térmica" at Kabum R$ 35.00
    When I create a buy plan
    Then no extras are added and the real total is R$ 300.00

  Scenario: Cap respected
    Given line "Fan" qty 2 at Kabum R$ 20.00, shipping R$ 30.00, free from R$ 60.00
    And line "Fan" has an extra-units cap of 0
    When I create a buy plan
    Then the plan buys exactly 2 needed units of "Fan"
    And no extras are added and the real total is R$ 70.00

  Scenario: One more unit of a line pays off with the default cap
    Given line "Fan" qty 2 at Kabum R$ 20.00, shipping R$ 30.00, free from R$ 60.00
    And line "Fan" has refs "pc-1, pc-2"
    When I create a buy plan
    Then the plan buys exactly 2 needed units of "Fan"
    And the needed units of "Fan" keep the refs "pc-1, pc-2"
    And "Fan" x1 appears under Extras without refs and the real total is R$ 60.00

  Scenario: The default cap is one unit even when two more would be cheaper
    Given line "Fan" qty 1 at Kabum R$ 20.00, shipping R$ 45.00, free from R$ 60.00
    When I create a buy plan
    Then the plan buys exactly 1 needed units of "Fan"
    And no extras are added and the real total is R$ 65.00

  Scenario: On a tie nothing extra is bought
    Given line "Cooler" qty 1 at Kabum R$ 270.00, shipping R$ 30.00, free from R$ 300.00
    And useful extra "Pasta térmica" at Kabum R$ 30.00
    When I create a buy plan
    Then no extras are added and the real total is R$ 300.00

  Scenario: An extra reaches a coupon minimum
    Given line "SSD 4TB" qty 1 at Kabum R$ 1,480.00, free shipping
    And useful extra "Pasta térmica" at Kabum R$ 25.00
    And verified CUPOM100 worth R$ 100.00, min R$ 1,500.00
    When I create a buy plan
    Then "Pasta térmica" x1 appears under Extras without refs and the real total is R$ 1,405.00

  Scenario: An extra reaches a cashback minimum although pay now rises
    Given line "SSD 1TB" qty 1 at Kabum R$ 480.00, free shipping
    And useful extra "Pasta térmica" at Kabum R$ 25.00
    And Kabum cashback 10% cap R$ 50.00 min R$ 500.00
    When I create a buy plan
    Then "Pasta térmica" x1 appears under Extras without refs and the real total is R$ 455.00
    And pay now R$ 505.00, cashback R$ 50.00, real total R$ 455.00

  Scenario: An unverified coupon never justifies an extra
    Given line "Cooler" qty 1 at Kabum R$ 270.00, free shipping
    And useful extra "Pasta térmica" at Kabum R$ 25.00
    And unverified TALVEZ50 worth R$ 50.00, min R$ 290.00
    When I create a buy plan
    Then no extras are added and the real total is R$ 270.00
    And the optimistic total is R$ 270.00
