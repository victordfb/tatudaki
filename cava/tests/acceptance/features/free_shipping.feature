Feature: Group items so an order reaches free shipping

  Scenario: Grouping at one store beats splitting (US-BP-1)
    Given line "SSD 1TB" qty 1 and line "Cabo SATA" qty 1
    And Kabum sells SSD R$ 280.00 and Cabo R$ 30.00, shipping R$ 25.00, free from R$ 300.00
    And Pichau sells SSD R$ 270.00 and Cabo R$ 32.00, shipping R$ 40.00, free from R$ 500.00
    When I create a buy plan
    Then the plan has 1 Kabum order with both items, shipping R$ 0.00, total R$ 310.00

  Scenario: Free shipping at exactly the threshold
    Given line "SSD 1TB" qty 1
    And Kabum sells "SSD 1TB" card-only at R$ 300.00
    And Kabum shipping is R$ 25.00, free from R$ 300.00
    When fixture.json is planned with CreateBuyPlan
    Then the Kabum order has shipping R$ 0.00
    And the total is R$ 300.00

  Scenario: The threshold is checked on the price paid
    Given line "SSD 1TB" qty 1
    And Kabum sells "SSD 1TB" at R$ 295.00 PIX / R$ 305.00 card
    And Kabum shipping is R$ 25.00, free from R$ 300.00
    When fixture.json is planned with CreateBuyPlan
    Then the Kabum order pays by card with "SSD 1TB" at R$ 305.00 and totals R$ 305.00

  Scenario: The threshold is checked before coupons
    Given line "SSD 1TB" qty 1
    And Kabum sells "SSD 1TB" card-only at R$ 310.00
    And Kabum shipping is R$ 25.00, free from R$ 300.00
    And verified FIXO20 R$ 20.00 on "SSD 1TB" only
    When fixture.json is planned with CreateBuyPlan
    Then the Kabum order has shipping R$ 0.00
    And the total is R$ 290.00
